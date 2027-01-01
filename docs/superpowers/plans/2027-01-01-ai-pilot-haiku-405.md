# AI pilot, main run with Haiku: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Measure how often Haiku 5.5 is wrong when it unites works that no rule on a shared disc can decide.

**Architecture:** The package `pilot/` stays as it is. The draw gets a third stage and leaves out groups a rule could decide, works show more facts, the instructions get version 2, and the decision counts certain and likely matches together.

**Tech Stack:** Python, DuckDB, `anthropic` 2.25.0 (batch API), pytest.

**Spec:** `docs/superpowers/specs/2027-01-01-ai-pilot-haiku-405.md`, on top of `2027-01-01-ai-same-thing-pilot-405.md`.

## Global Constraints

- Model `claude-haiku-5-5` only. Hard limit $20 for the whole pilot, in the existing ledger `D:/catalogue-data/pilot-405/spending.jsonl` ($0.74 spent). Never `--first-run` again.
- Input: export `D:/catalogue-data/lab/build-23`. Output: `D:/catalogue-data/pilot-405`.
- No paid call before the owner's OK. `--estimate` is free.
- Trial 40 groups (10 known, 30 open); main run 660 groups (160 known, 500 open); 200 matches reviewed; 50 cases for the owner.
- "Go on" also needs an owner who disagrees with none of the 25 checked cases that the reviewers call right.
- Limits on 200: at most 4 wrong "go on", 5 to 11 "measure more", 12 or more "drop or change"; undecidable is wrong.
- The commands for discs, persons and recordings keep working as they are; only works changes.
- Targeted tests only: `.venv/Scripts/pytest tests/unit/pilot tests/unit/test_imports.py`. CI is the full suite. Every commit has `Refs #405`.

## Review Focus

- A group drawn in the trial or the test run comes back in the main run under another ID, because build 23 files other records under a work: it must be left out, by its records.
- A known group shows its proof: the matrix of the first entry also stands on another entry, in another spelling. It must be dropped.
- Answers of version 1 lie in the same file as those of version 2: they must not count, and nothing may be asked twice.
- One of the earlier key files is missing when the main run is drawn: the draw must stop, not silently exclude nothing.
- Fewer than 200 groups with a match: all are reviewed, the interval decides, and the report says how many there were.

---

### Task 1: Draw the trial and the main run

**Files:** modify `pilot/draw.py`, `pilot/run.py`, `pilot/review.py`, `pilot/score.py` (stage choices); test `tests/unit/pilot/test_draw.py`, `test_tasks.py`

**Interfaces:**
- Produces: `STAGES = ("test", "trial", "main")` in `pilot/model.py`, used by every `--stage`; `wanted(stage, tasks) -> dict[str, int]`; `_mix(raws, n, seed, stage)`.

- [ ] **Step 1: Failing tests**
  - `wanted("trial", ["works"]) == {"known": 10, "open": 30}`; `wanted("main", ["works"]) == {"known": 160, "open": 500}`; `wanted("test", ...)` unchanged.
  - `_mix` for 160 in the stages trial and main: 80 groups with two true things, 80 with one, none of kind EASY; for the stage test unchanged.
  - `test_later_draws_share_no_record_with_earlier_ones`: after `draw(..., "test")`, a main draw on a catalogue in which one test work has one more record returns no group that holds a record of a test group.
  - `test_main_draw_needs_the_earlier_keys`: `draw(..., "main")` without `keys-trial.jsonl` or `keys-test.jsonl` raises `SystemExit` that names the file; the trial needs `keys-test.jsonl`.
- [ ] **Step 2:** Run them, expect FAIL.
- [ ] **Step 3: Implement.** Exclude a group when any of its records is in the keys of an earlier stage. Ask each task for `SPARE * need + number of earlier groups` as today.
- [ ] **Step 4:** Run `test_draw.py` and `test_tasks.py`, expect PASS.
- [ ] **Step 5:** Commit `Draw a trial and a main run that share no record with earlier runs`.

### Task 2: Works without a shared disc, with number and matrix

**Files:** modify `pilot/tasks/works.py`, `tests/unit/pilot/conftest.py` (`disc_id` in `record`); test `tests/unit/pilot/test_tasks.py`

**Interfaces:**
- Produces: table `settled(norm)` with the titles a rule could decide; facts `labels_and_numbers` (at most 8) and `matrices` (at most 8, as written) per entry; `numbers()` also returns `by_rule`.

- [ ] **Step 1: Failing tests**
  - One test per reason: two works of one title share a recording, a disc (`disc_id`), a matrix of at least four digits, or number and family, or label without a family (`issue`, not `uncertain`): the group is not among `open_groups` and counts in `by_rule`. Another: with none of them it is drawn.
  - `test_work_shows_number_and_matrix`: an entry on "Odeon O-1" with matrix "Be 1" has `labels_and_numbers == ["Odeon O-1"]` and `matrices == ["Be 1"]`.
  - `test_known_work_shares_no_disc_or_number`: an entry of the same work on the disc or number of the first entry is not shown in the group.
  - `test_proof_matrix_elsewhere_drops_the_group`: when another entry shows the first entry's matrix as "BE-1", `leaks(raw)` is true.
- [ ] **Step 2:** Run them, expect FAIL.
- [ ] **Step 3: Implement.** In known groups set `hidden[i] = [matrix of the first entry]` for every entry but the first. `open_groups` in `numbers()` counts the rest without `by_rule`, because the cost of a full run is worked out from it.
- [ ] **Step 4:** Run `test_tasks.py`, expect PASS.
- [ ] **Step 5:** Commit `Show number and matrix of works and leave shared discs to a rule`.

### Task 3: Instructions, version 2

**Files:** modify `pilot/ask.py`; test `tests/unit/pilot/test_ask.py`, `test_run.py`

- [ ] **Step 1: Failing tests**
  - `VERSION == "2"`.
  - The system text holds the rules of the spec's point 6: only labels in the lists; one place per entry, a chain forms one set with the certainty of its weakest link; an entry that mixes several things is unclear; a single entry forms a set only with a candidate (so far said for works only).
  - The text for works says what is enough for "certain" (same title with the same composer, or with the same matrix) and that the same title alone is never enough.
  - `test_answers_of_an_older_version_are_asked_again`: with a version 1 answer in the file, `run` asks the group again and keeps the old line.
- [ ] **Step 2:** Run them, expect FAIL.
- [ ] **Step 3:** Write the text. Nothing in it may come from a group of the test run.
- [ ] **Step 4:** Run both files, expect PASS.
- [ ] **Step 5:** Commit `Make the instructions of the AI pilot clearer`.

### Task 4: Count certain and likely together

**Files:** modify `pilot/review.py`, `pilot/score.py`; test `tests/unit/pilot/test_review.py`, `test_score.py`, `test_whole_run.py`

**Interfaces:**
- Produces: `choose(verdicts, keys, seed, matches: int = 200) -> list[dict]`; `match_rate(rows, answers, task, model, certain: bool | None = None) -> tuple[int, int, int]` (None: both kinds), in place of `open_rate`; `capped(decision: str, wrong_alike: int, alike: int) -> str`.

- [ ] **Step 1: Failing tests**
  - `choose`: 300 groups, half with a certain and half with a likely match: 200 rows, one per group, both kinds among them. A group with a certain and a likely match gives one row, and which pair it is depends on the seed, not on the kind.
  - `match_rate(..., None)` adds both kinds; with True or False only one.
  - `capped("go on", 6, 100) == "measure more"`, `capped("go on", 5, 100) == "go on"`, `capped("drop or change", 0, 100) == "drop or change"`, `capped("go on", 0, 0) == "go on"`.
  - `report`: the result of the open cases comes from both kinds and is capped by the known look-alikes that were joined (certain or likely); certain and likely stand beside it, each with its interval; the number of groups with a match and of reviewed ones is named.
- [ ] **Step 2:** Run them, expect FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the whole folder and `test_imports.py`, expect PASS.
- [ ] **Step 5:** Commit `Decide the AI pilot on certain and likely matches together`.

### Task 5: Try it on build 23, review, pull request

- [ ] **Step 1:** Draw the trial: `python -m pilot draw --export D:/catalogue-data/lab/build-23 --discs D:/catalogue-data/lab/works/runs/discs --gnd D:/catalogue-data/works/gnd-musical-works.jsonl.gz --discogs D:/catalogue-data/discogs_shellac_v2.jsonl --out D:/catalogue-data/pilot-405 --stage trial --tasks works`. Expected: 10 known, 30 open, nothing short, `open_groups` about 40,086.
- [ ] **Step 2:** Read all 40 groups. No known group may show its answer.
- [ ] **Step 3:** `run --stage trial --model claude-haiku-5-5 --estimate`. Expected: below $0.20 as the highest possible cost.
- [ ] **Step 4:** Fresh reviewer agent over the branch, focus on the Review Focus above. Fix what matters, test first.
- [ ] **Step 5:** Push, pull request with `Refs #405`, green CI. **Stop: the owner approves the merge and the spending for the trial and the main run together.**

### Task 6: Trial (paid, after the OK)

- [ ] **Step 1:** Run it. Expected about $0.01.
- [ ] **Step 2:** `review --stage trial --all`, then one fresh agent reads the 40 groups against the raw records.
- [ ] **Step 3:** If more than 2 of 40 answers are unusable, or a wrong match follows from an instruction: change the instructions, raise `VERSION`, and draw a new trial as `--stage trial2`. Otherwise go on.

### Task 7: Main run and decision

- [ ] **Step 1:** Draw `--stage main --tasks works`, `--estimate`, run. Expected about $0.20.
- [ ] **Step 2:** `review --stage main`. 8 fresh agents check 25 cases each and write `reviews-main-<n>.jsonl`.
- [ ] **Step 3:** `review --stage main --owner`. Show the owner the 50 cases with the raw data side by side; save the answers in `owner-main.jsonl`.
- [ ] **Step 4:** `score --stage main`. Report on #405, the owner's decision on #404. On "go on", the design for storing and applying the verdicts starts under #404.
