# One work per recording (#365) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A new build step B4b gives the entries of one recording that name the same piece the same work.

**Architecture:** `catalogue/works/recording_rule.py` holds the rule without database access. `catalogue/works/recording_works.py` loads the recordings, decides and writes, and offers a dry run, built like `catalogue/dominant_name_links.py`. The step runs directly after the recording merges (B4), so no merge can use a moved link as evidence.

**Tech Stack:** Python 3, psycopg 3, PostgreSQL, pytest.

**Spec:** `docs/superpowers/specs/2026-12-26-recording-works-365.md`. The section "The rule" is binding. The measured prototype is `D:\catalogue-data\agent-scratch-2026-12-26-rule-lab\issue-365\rule.py` (`decide` with `BASE`); where the spec leaves a detail open, it decides.

## Global Constraints

- English in code, comments, commits and docs. Every commit has the line `Refs #365`. Work on the branch `feature/recording-works-365`.
- Values: title similarity at least 0.6; new link `method = 'recording'`, `confidence = 0.5`, `status = 'candidate'`; old link `status = 'rejected'`, everything else in the row unchanged.
- No migration. A second run over unchanged data writes nothing.
- The step changes only `mention_work` and `work_redirect`. It never deletes a work.
- Unit tests: `.venv/Scripts/pytest <file>`. DB tests: `docker compose run --rm test pytest <file>`, after `docker ps` shows no `db-test` of another session. Never run the full suite locally.
- No full build and no write to the local `catalogue` database without the owner's OK. Before a build, `df -h /c` must show at least 12 GB free.

## Review Focus

- An entry without title words ("?") or without credits must not match everything: `test_empty_titles_are_not_alike` (Task 1).
- Three works in a chain (A to B, B to C) must end on one work: `test_a_chain_ends_on_one_work` (Task 1).
- The input order of the entries must not change the result: `test_order_does_not_matter` (Task 1).
- A work rejected by hand on an entry must not come back as its moved link: `test_a_rejected_work_is_no_target` (Task 2).
- An old public work URL must redirect and not answer 410: `test_a_work_emptied_by_b4b_redirects` (Task 3).

---

### Task 1: The rule

**Files:**
- Create: `catalogue/works/recording_rule.py`
- Test: `tests/unit/catalogue/works/test_recording_rule.py`

**Interfaces:**
- Consumes: `normalize`, `trigrams_folded`, `set_similarity` (`works/text.py`); `Signals`, `text_signals`, `contradicts` (`works/signals.py`); `GENERIC_TITLES` (`works/clustering.py`).
- Produces:
  - `PLACEHOLDER_KEYS: frozenset[str]`, the set `PLACE` of the prototype
  - `@dataclass(frozen=True) class Entry`: `mention_id: int, title: str, segment: str, work_id: int, method: str, confidence: float, composers: frozenset[str], rejected: frozenset[int] = frozenset()`
  - `@dataclass(frozen=True) class Work`: `id: int, title: str, composer_key: str | None, authority: bool, links: int, ancestors: tuple[int, ...] = (), signals: Signals = EMPTY`. `signals` includes those of the ancestors; `links` counts the entries in the whole catalogue.
  - `class Move(NamedTuple)`: `mention_id: int, from_work: int, to_work: int, how: str, evidence_mention: int`; `how` is `title`, `segment` or `numbers`
  - `class Held(NamedTuple)`: `mention_id: int, reason: str`; `reason` is `composer`, `ambiguous` or `authority`
  - `decide(entries: Sequence[Entry], works: Mapping[int, Work]) -> tuple[list[Move], list[Held]]`, both sorted by `mention_id`
  - `split(entries: Sequence[Entry], targets: Mapping[int, int]) -> bool`: two entries have titles alike by at least 0.6 on different works after the moves (`targets`: mention to work)

- [ ] **Step 1: Write the failing tests.** Helpers: `e(mid, title, work, *composers, method="local", segment=None, conf=0.5)` (the segment defaults to the title) and `w(id, title, composer=None, authority=False, links=1, **kw)`. `moves(entries, works)` returns `{mention_id: to_work}`, `reasons(...)` returns `{mention_id: reason}`.

```python
def test_a_missing_composer_moves_to_the_named_one():
    ws = works(w(1, "En dansant la samba"), w(2, "En dansant la samba", "johnson"))
    assert moves([e(1, "En Dansant La Samba", 1), e(2, "En dansant la samba", 2, "johnson", "poterat")], ws) == {1: 2}

def test_segment_unites_a_title_with_an_addition():
    ws = works(w(1, "Gitarren-Ständchen", "lincke", links=5), w(2, "Guitarren-Ständchen", "lincke"))
    es = [e(1, "Gitarren-Ständchen : Walzerlied, op. 120", 1, "lincke", "samson", segment="Gitarren-Ständchen"),
          e(2, "Guitarren-Ständchen", 2, "lincke")]
    found, _ = decide(es, ws)
    assert [(m.mention_id, m.to_work, m.how) for m in found] == [(2, 1, "segment")]

def test_authority_work_wins_over_more_local_entries():
    ws = works(w(1, "Carioca", links=50), w(2, "The carioca", "youmans", authority=True))
    es = [e(1, "Carioca", 1), e(3, "Carioca", 1), e(2, "Carioca", 2, "youmans", method="composer_exact")]
    assert moves(es, ws) == {1: 2, 3: 2}

def test_numbers_need_a_work_that_carries_them():
    a, b = "Concerto no. 1 in E flat major", "Klavierkonzert Nr. 1 in Es-Dur"
    es = [e(1, a, 1, "liszt"), e(2, b, 2, "liszt", method="composer_fuzzy")]
    good = w(2, "Konzerte, Klavier, R 455 (Es-Dur)", "liszt", True, signals=text_signals("Konzerte, Klavier (Es-Dur)"))
    bad = w(2, "Litaneien", "liszt", True, signals=text_signals("Litaneien"))
    assert moves(es, works(w(1, a, "liszt"), good)) == {1: 2}
    assert moves(es, works(w(1, a, "liszt"), bad)) == {}

def test_the_composer_most_entries_credit_wins():
    ws = works(w(1, "Serenata", "drigo", links=99), w(2, "Serenata", "toselli"))
    assert moves([e(1, "Serenata", 1, "drigo", "toselli"), e(2, "Serenata", 2, "toselli")], ws) == {1: 2}

def test_contradicting_composers_stay():
    ws = works(w(1, "Serenata", "drigo"), w(2, "Serenata", "toselli"))
    es = [e(1, "Serenata", 1, "drigo"), e(2, "Serenata", 2, "toselli")]
    assert moves(es, ws) == {} and "composer" in reasons(es, ws).values()

def test_no_composer_between_two_composers_stays():
    ws = works(w(1, "American Tune"), w(2, "American Tune", "brown"), w(3, "American Tune", "sylva"))
    es = [e(1, "American Tune", 1), e(2, "American Tune", 2, "brown"), e(3, "American Tune", 3, "sylva")]
    assert 1 not in moves(es, ws) and reasons(es, ws)[1] == "ambiguous"
```

  Further tests, one assertion each in the same style:
  - `test_one_letter_apart_is_the_same_composer`: "berking" and "berkin" unite; "bach" and "back" do not (keys under 5 letters must be equal).
  - `test_placeholders_are_no_composer`: an entry crediting only "uberliefert" moves to a work by "cottrau".
  - `test_contradicting_numbers_stay`: "Walzer op. 39, Nr. 15" and "Walzer op. 39, Nr. 5", both "brahms".
  - `test_two_authority_works_stay` with reason `authority`; `test_the_part_wins_over_its_whole`: with work 1 in the `ancestors` of work 2, both authority works, the entry on 1 moves to 2.
  - `test_a_guessed_authority_work_is_no_target`: "In The House-Blues" (local) stays when "In the house" has only `title_only` entries.
  - `test_title_only_gives_way_to_a_credited_composer`: "König Karl-Marsch" moves from "eilenberg" (authority, `title_only`, no credits) to "unrath" (local). With `composer_exact` instead it stays.
  - `test_a_generic_local_title_is_no_target`: "Die geschiedene Frau" does not move to the local work "Potpourri".
  - `test_a_rejected_target_is_skipped`: with `rejected={2}` the entry stays.
  - `test_empty_titles_are_not_alike`: "?" and "..." on two works give no move and `split` is false.
  - `test_a_chain_ends_on_one_work`: "Mein Herz sagt ja" on three local works without composer, with "schroder", and an authority work; all entries end on the authority work.
  - `test_order_does_not_matter`: `decide` gives the same result for every permutation of the entries of the last test.
- [ ] **Step 2:** Run `.venv/Scripts/pytest tests/unit/catalogue/works/test_recording_rule.py`. Expected: import error.
- [ ] **Step 3: Implement.** Port `alike`, `meet`, `near`, `numok`, `generic`, `rank` and `decide` from the prototype under readable names. Differences to the prototype:
  - Two titles without trigrams are never alike. `composers` arrive without placeholders removed; the rule removes them, also from `Work.composer_key`.
  - Sort the entries by `mention_id` first.
  - If all entries of a target move themselves, follow to their target until a work keeps an entry. Skip a target in `rejected`.
  - Cache `normalize`, trigrams and signals per title with `lru_cache(maxsize=200_000)`.
  - The docstring states the rule, names the spec and says that the links are evidence for nothing.
- [ ] **Step 4:** Run the tests again. Expected: all pass.
- [ ] **Step 5:** Commit `Add the rule for one work per recording`.

### Task 2: The pass

**Files:**
- Create: `catalogue/works/recording_works.py`
- Modify: `catalogue/works/evaluate.py` (`rematch`), `catalogue/quality_sample/rows.py` (`WHY`)
- Test: `tests/integration/catalogue/works/test_recording_works.py`, `test_work_evaluate.py`

**Interfaces:**
- Consumes: Task 1; `side_credits` (`works/sides.py`), `work_signals` (`works/signals.py`), `MAX_DEPTH` (`works/matching.py`), `Progress`.
- Produces: `METHOD = "recording"`, `CONFIDENCE = 0.5`, and `unite_works(conn, recording_ids: set[int] | None = None, commit: bool = True, write: bool = True) -> dict[str, int | float]` with the keys `recordings` (at least 2 works), `moves`, `title`, `segment`, `numbers`, `held_composer`, `held_ambiguous`, `held_authority`, `comparable`, `split_before`, `split_after`, `emptied`, `changed`, `load_s`, `decide_s`. The decisions stay in the temp table `_rw_move (mention_id, from_work, to_work, how, evidence_mention)` until the transaction ends.

- [ ] **Step 1: Write the failing tests.** Insert the works and `mention_work` rows directly on mentions of the fixtures that share a confirmed recording; set their titles in the test.
  - `test_the_link_moves_and_the_old_one_is_rejected`: the entry has `(target, 'recording', 'candidate', 0.5)` and `(old, 'local', 'rejected')`; `title_kind` and `segment` of the new row come from the old one.
  - `test_an_emptied_local_work_redirects`: its row in `work_redirect` points to the work that took most of its entries, the lower ID on a tie; the work row still exists.
  - `test_a_work_with_entries_elsewhere_stays`: no redirect.
  - `test_a_second_run_changes_nothing`: the second result has the same `moves` and `changed == 0`.
  - `test_a_move_is_undone_when_its_evidence_is_gone`: after the evidence entry's link is deleted, a run removes the `recording` row, sets the old one back to `candidate` and deletes the redirect.
  - `test_a_rejected_work_is_no_target`: the entry has the target as a hand-made `rejected` row; nothing moves.
  - `test_left_out_entries`: parametrize over link status `candidate` of the mention, title "A / B", `side_uncertain`, `contained_in`, and two work links; no move.
  - `test_dry_run_writes_nothing`: with `write=False`, `mention_work` and `work_redirect` are unchanged and `_rw_move` holds the move.
  - In `test_work_evaluate.py`, `test_rematch_compares_with_the_link_before_the_move`: a moved entry whose original work still matches does not count as moved.
- [ ] **Step 2:** Run both files in Docker. Expected: import error; the rematch test fails.
- [ ] **Step 3: Implement.**
  - **Original links.** If an entry has a `recording` row, its original link is its `rejected` row that is not the target of that move; read it as if it were `candidate` and ignore the `recording` row. All other `rejected` rows go to `Entry.rejected`. `Work.links` counts original links.
  - **Load.** Select into a temp table the confirmed mentions of recordings with at least two different works, then read it in chunks of 5,000 recordings and call `side_credits` per chunk. Resolve works through `work_redirect` only if the old work is not `local`: redirects of local works are this step's own.
  - **`comparable`, `split_before`, `split_after`** count recordings with at least two confirmed entries that have exactly one work and no " / " in the title. Recordings on a single work count as comparable, so get their number with SQL.
  - **Write** as sets from temp tables, only rows that differ: undo old moves that no longer hold, set the old rows to `rejected`, insert the `recording` rows, then update the redirects of local works.
  - **`rematch`** reads the original links in the same way. Put the SQL for it into one constant in `recording_works.py` and use it in both places.
  - `WHY["recording"] = "Taken from another record of the same recording with the same title."`
  - Log with `Progress("B4b works per recording", total, logger=log)`.
- [ ] **Step 4:** Run both files, `test_work_links.py` and `tests/unit/catalogue/works/`. Expected: all pass.
- [ ] **Step 5:** Commit `Give the entries of a recording one work`.

### Task 3: Build step B4b

**Files:**
- Create: `rebuild/stage_b_recording_works.py`
- Modify: `rebuild/build.py` (`STEPS`, `steps`), `tests/rebuild_helpers.py` (`build_through`, stage `b4b` after `b4`), `.github/workflows/catalogue-job.yml:156` (add `B4b` to `step`), `docs/pipeline.md`, `docs/data-model.md`, `docs/operations.md` (part 3 now also runs B4b)
- Test: `tests/rebuild/test_stage_b_recording_works.py`, `test_build.py`, `test_ids.py`, `tests/unit/test_deploy_workflows.py`

**Interfaces:**
- Consumes: `unite_works` from Task 2.
- Produces: `run_recording_works(conn) -> dict[str, int]` with `links` (the moves), `changed`, `emptied`, called with `commit=False`.

- [ ] **Step 1: Write the failing tests.**
  - `test_build.py`: `assert STEPS[STEPS.index("B4"):STEPS.index("B5") + 1] == ("B4", "B4b", "B5")`.
  - `test_deploy_workflows.py`: the `step` pattern of the job workflow accepts every name in `STEPS`. Extend the existing test for that pattern if there is one.
  - Stage test after the model of `test_stage_b_dominant_names.py`: build through `b4b`, split one recording over two local works, run twice; the first run moves at least 1 link, the second has `changed == 0`.
  - `test_ids.py`, `test_a_work_emptied_by_b4b_redirects`: build 1 is live with two local works on one recording (`unite_works` patched to do nothing); build 2 runs with the step. The emptied work's old public ID is in `work_redirect` of `live`, points to the surviving work's public ID, and is not in `id_gone`.
- [ ] **Step 2:** Run the four files (the unit test without Docker). Expected: they fail on the missing step.
- [ ] **Step 3: Implement the step and update the docs.** `pipeline.md` gets a row for `B4b` after `B4`; Task 5 fills in the runtime. `data-model.md` says at `mention_work` that `rejected` means a hand decision or, next to a `recording` row, the link before the move.
- [ ] **Step 4:** Run the four files, `test_stage_b_works.py` and `tests/integration/catalogue/test_pipeline.py`. Expected: all pass. A changed reference is accepted only if a `recording` link explains it.
- [ ] **Step 5:** Commit `Run one work per recording as build step B4b`.

### Task 4: Dry run and review sample

**Files:**
- Modify: `catalogue/works/recording_works.py`, `tests/unit/test_imports.py` (add both modules)
- Test: `tests/integration/catalogue/works/test_recording_works.py`

**Interfaces:**
- Produces: `python -m catalogue.works.recording_works --dry-run [--sample N] [--seed 365] [--review FILE]`. It always rolls back. Without `--dry-run` it returns 2 and points to B4b. `--sample N` limits it to N random recordings with at least two works.

- [ ] **Step 1: Write the failing tests.**
  - The dry run prints the counts and changes nothing; without `--dry-run` the result is 2 with "B4b" in stderr.
  - `--review FILE` writes a UTF-8 CSV with up to 100 random moves plus as many further ones as needed for at least 40 of each `how`. Columns: `random` (1 for the first 100), `how, recording_id, source, external_id, mention_id, title, credits, from_work, from_title, from_composer, to_work, to_title, to_composer, evidence_source, evidence_external_id, evidence_title`. The same seed gives the same rows.
- [ ] **Step 2:** Run the file. Expected: the new tests fail.
- [ ] **Step 3: Implement** after the model of `main` and `write_review` in `catalogue/dominant_name_links.py`.
- [ ] **Step 4:** Run the file and `tests/unit/test_imports.py`. Expected: all pass.
- [ ] **Step 5:** Commit `Add a dry run with review sample for works per recording`.

### Task 5: Measure on build 21, review, PR

No code, unless a result asks for a fix. The dry run reads the local `catalogue` database and rolls back.

- [ ] **Step 1:** Check `pg_stat_activity` for long-running queries; ask the owner if there are any.
- [ ] **Step 2:** Run the dry run with `--sample 10000`. Extrapolate to about 42,200 recordings: `load_s` plus `decide_s` times 4.2. If the result is above 3 minutes, stop and tell the owner.
- [ ] **Step 3:** Run it on all recordings with `--review recording-works-review.csv`. Move the CSV to the rule lab folder `issue-365`; it is not committed. Expected: about 33,200 moves, about 8,400 emptied works, split recordings from about 25 % to about 2 %. If the number of moves differs by more than 5 % from `moves.pkl` of the prototype, find the reason first.
- [ ] **Step 4:** Check the five recordings of the spec's table in `_rw_move`.
- [ ] **Step 5:** A fresh agent reviews the rows against the raw records (`source_record.payload`) and gives right, wrong or unclear with a reason. At most 3 of the 100 random rows may be wrong; report each `how` separately. If `segment` or `numbers` has more than 3 % wrong, leave that kind out and repeat steps 3 to 5. If the total is still above 3, stop and ask the owner.
- [ ] **Step 6:** Put the measured runtime into `docs/pipeline.md`. Post counts, review result and runtime in #365.
- [ ] **Step 7:** Fresh reviewer for the branch (`superpowers:requesting-code-review`), then push and open the PR with `Refs #365`. Merge after green CI and the owner's OK.

### Task 6: After the merge, only with the owner's OK

- [ ] **Step 1:** Local full build, about 3 hours. It can be the build that #109 and #364 wait for. Because the changes then arrive together, compare the works with the dry run from Task 5.
- [ ] **Step 2:** Post in #365: split recordings before and after with the reasons for the rest, works recall on the #67 list (at least 73.7 %), "work wrong" in the #261 sample before and after, the number of works in `id_gone`, and the runtime of B4b (at most 3 minutes).
- [ ] **Step 3:** Create the issue for the second effect (uniting whole works across recordings) with the counts from the spec, labels `enhancement`, `area: works`, `track: quality`, blocked by #365.
- [ ] **Step 4:** Close #365 when every "Done when" point of the spec is met.
