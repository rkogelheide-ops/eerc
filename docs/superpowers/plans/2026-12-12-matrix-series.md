# Matrix Series Across Labels (#104 part a) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One recording row per real recording across labels: Lindström-shaped values read as Lindström on any label, and recordings with the same matrix in different scopes merged when the records' own facts agree strongly.

**Architecture:** Part 1 changes the key derivation (`catalogue/matrix.py`, `catalogue/matrix_keys.py`, `NORMALIZER_VERSION` 6 -> 7); the existing `renormalize` moves mentions. Part 2 adds a reversible merge layer on top of the keys, following the disc-merge pattern (`source_record.own_disc_id`, migration 013): a new job `merge-recordings` computes evidence per key pair, groups strong pairs, moves the mentions of the other keys to one recording and remembers each mention's own recording in `mention.own_recording_id`; `recording_link` + `recording_redirect` record the merge. A re-run writes only the difference; vanished evidence undoes a merge.

**Tech Stack:** Python 3, psycopg 3, PostgreSQL (pg_trgm), pytest in Docker.

**Spec:** `docs/superpowers/specs/2026-12-12-matrix-series-design.md`

## Global Constraints

- All tests run in Docker: `docker compose run --rm test pytest <path>`; in a worktree use `docker compose -p eerc-<worktree> run --rm test ...`. No Docker test suites while a container `eerc-catalogue-run-*` is running.
- Migrations change the schema only, no backfill (AGENTS.md). `own_recording_id` null means "same as `recording_id`".
- Every rule cites its source or says "empirical" with n, agreement, baseline, date, script (`docs/catalogue-matrix-notes.md`, "Evidence rule").
- No full run on the local `catalogue` DB or staging without the owner's OK and a runtime estimate from a ~10,000-row sample. Pipeline jobs stay below 3 h.
- A false merge is worse than a missed one. Derived facts never count as evidence: person links with `link_method = 'recording_context'` are excluded; evidence is computed per key (per `coalesce(own_recording_id, recording_id)`), never per merged recording.
- v1 has no hand review: weak pairs are only listed (owner, 2026-12-12; review UI is #128).
- Code, comments, docs, commits in English; commits end with `Refs #104` and the Co-Authored-By line.
- Split rules inside a family (sub-series) and the evidence thresholds need the owner's OK before they go into a run.

## Review Focus

1. **Hand-confirmed link on a merged key.** A `link_decision` that confirms a mention on recording B must keep working after B is merged into A (mention ends up on A, confirmed) and after the undo (back on B). Test in Task 7.
2. **Import after a merge.** A new record whose key is B (merged into A) must land on A with `own_recording_id = B`, not on the empty row B. Test in Task 7.
3. **Re-run after a rule change.** `renormalize` followed by `merge-recordings` must end in the same groups as before when the evidence did not change, and the recording IDs of the group targets stay. Test in Task 7.
4. **Old URL of a merged recording.** `/recording/<B>` redirects to A after the merge, and shows B again after the undo. Test in Task 6.
5. **Matrix search for the merged-away key.** Searching the matrix value of B finds A's mentions. Test in Task 7.

---

### Task 1: Lindström-shaped values on any label

**Files:**
- Modify: `catalogue/matrix.py` (new `LINDSTROM_SHAPE`, `NORMALIZER_VERSION = "7"`)
- Modify: `catalogue/matrix_keys.py` (`derive_key`)
- Test: `tests/unit/test_matrix_keys.py`

**Interfaces:**
- Produces: `catalogue.matrix.LINDSTROM_SHAPE: re.Pattern` — matches a value that starts with an optional process sign (`£W`, `£`, `W`, `P`), a size code `x`/`xx`/`xxx` (any case) and a series `A`, `B`, `Be`, `Bo` (any case) not followed by another letter, then an optional separator and a digit. `Ph` (Fonotipia) never matches.
- Produces: `derive_key` reads a value matching `LINDSTROM_SHAPE` with `family="lindstrom", scope="lindstrom"` and `uncertain=True` when the registry gives no `lindstrom` family for the label (other family, `label:<id>`, `generic:` or placeholder). Values without the size code are unchanged.

- [ ] **Step 1: Write the failing tests**

```python
def test_lindstrom_shape_on_decca_is_lindstrom():
    k = derive_key("XXB 6993", label="Decca", catalog_no="29012", match=REG.resolve("Decca"))
    assert (k.key, k.uncertain) == ("lindstrom|B|6993|", True)

def test_lindstrom_shape_on_placeholder_label():
    k = derive_key("xxB 7098", label="ZZ [Label unbekannt]", catalog_no=None, match=REG.resolve("ZZ [Label unbekannt]"))
    assert k.key == "lindstrom|B|7098|"

def test_plain_series_without_size_code_keeps_label_scope():
    assert derive_key("B 6993", label="Decca", catalog_no=None, match=REG.resolve("Decca")).key == "decca|B|6993|"

def test_fonotipia_size_prefix_is_not_lindstrom():
    assert not derive_key("xPh 1234", label="Decca", catalog_no=None, match=REG.resolve("Decca")).key.startswith("lindstrom|")

def test_lindstrom_label_unchanged():
    k = derive_key("xxB 6993", label="Odeon", catalog_no="O-8613", match=REG.resolve("Odeon"))
    assert (k.key, k.uncertain) == ("lindstrom|B|6993|", False)
```

(`REG = default_registry()`, as elsewhere in the file.)

- [ ] **Step 2: Run to verify they fail**

Run: `docker compose run --rm test pytest tests/unit/test_matrix_keys.py -k lindstrom_shape -v`
Expected: FAIL (key `decca|XXB|6993|`).

- [ ] **Step 3: Implement** `LINDSTROM_SHAPE` in `catalogue/matrix.py` and the check in `derive_key` before `normalize_matrix` (also inside `split_combined`'s calls, via the same family/scope). Raise `NORMALIZER_VERSION` to `"7"` with a comment naming #104 part a. Comment cites Englund/Lotz and Zwarg (size code `x` is Lindström-specific, see notes item 13).

- [ ] **Step 4: Run to verify they pass**, plus the whole file and `tests/unit/test_matrix.py`.

Run: `docker compose run --rm test pytest tests/unit/test_matrix_keys.py tests/unit/test_matrix.py -v`
Expected: PASS.

- [ ] **Step 5: Commit** `Read Lindström-shaped matrices as Lindström on any label`.

### Task 2: Lindström take plus dubbing mark

**Files:**
- Modify: `catalogue/matrix.py` (`normalize_matrix`, Lindström branch)
- Test: `tests/unit/test_matrix.py`, `tests/unit/test_matrix_keys.py`

**Interfaces:**
- Produces: for family `lindstrom`, a rest of the form `-<take>-<mark>` with mark `0`, `00`, `O`, `OO` (letter O for zero) gives `take = <take>`, `take_raw = "<take>-<mark as digits>"`, key without take.

- [ ] **Step 1: Write the failing tests**

```python
def test_lindstrom_take_and_dubbing():
    k = normalize_matrix("Odeon", "XXB 6993-4-0")
    assert (k.key, k.take, k.take_raw, k.uncertain) == ("lindstrom|B|6993|", 4, "4-0", False)

def test_lindstrom_take_and_dubbing_letter_o_glued():
    k = normalize_matrix("Odeon", "XXB6995-3-O")
    assert (k.key, k.take, k.take_raw) == ("lindstrom|B|6995|", 3, "3-0")

def test_lindstrom_take_and_dubbing_on_decca():
    k = derive_key("XXB6995-3-O", label="Decca", catalog_no="29012", match=REG.resolve("Decca"))
    assert (k.key, k.take) == ("lindstrom|B|6995|", 3)   # in tests/unit/test_matrix_keys.py

def test_lindstrom_dubbing_alone_unchanged():
    k = normalize_matrix("Odeon", "Be 100-0")
    assert (k.key, k.take) == ("lindstrom|BE|100|", None)
```

- [ ] **Step 2: Run to verify they fail** — `docker compose run --rm test pytest tests/unit/test_matrix.py -k dubbing -v`, expected FAIL (no number, uncertain).
- [ ] **Step 3: Implement** a Lindström-only pre-step that recognises the trailing `-<1-2 digits>-<0|00|O|OO>` before `MATRIX`/`REST`; comment cites Englund ("-0" dubbing, "-00" montage) and the test case in #104.
- [ ] **Step 4: Run** `tests/unit/test_matrix.py tests/unit/test_matrix_keys.py`, expected PASS.
- [ ] **Step 5: Commit** `Read Lindström take plus dubbing mark (-4-0)`.

### Task 2b: "Side A" prefix without colon (#60)

**Files:**
- Modify: `catalogue/matrix_keys.py` (`SIDE_PREFIX`)
- Test: `tests/unit/test_matrix_keys.py`
- Modify: `docs/catalogue-matrix-notes.md` ("Combined values")

**Interfaces:**
- Produces: `SIDE_PREFIX` also removes `Side <1-2 letters or digits>` followed by `-` (`Side A - 10127-2`, `Side 2 - CA22681-5A`) or by whitespace and a digit (`side B 2554`). A side token glued to the matrix (`Side A5941`) is not removed: the `A` may be the matrix prefix. The colon form (`Side A:`) is unchanged. As before, this applies only when the whole value does not parse (rule 3).

Context: Odéon and Capitol from #60 are already fixed by part (b) (`Odéon` -> `lindstrom`, Capitol spellings -> `label:16`); 1,427 raw keys still start with "Side" (local DB, 2026-12-12).

- [ ] **Step 1: Write the failing tests**

```python
def test_side_prefix_with_dash():
    k = derive_key("Side A - 10127-2", label="Victor", catalog_no=None, match=REG.resolve("Victor"))
    assert (k.key, k.take) == ("label:14||10127|", 2)

def test_side_prefix_with_space_before_number():
    assert derive_key("side B 2554", label="Victor", catalog_no=None, match=REG.resolve("Victor")).key == "label:14||2554|"

def test_side_glued_to_matrix_stays_raw():
    assert "|raw:" in derive_key("Side A5941", label="Victor", catalog_no=None, match=REG.resolve("Victor")).key

def test_side_prefix_with_colon_unchanged():
    assert derive_key("Side A: A 8346", label="Victor", catalog_no=None, match=REG.resolve("Victor")).key == "label:14|A|8346|"
```

- [ ] **Step 2: Run to verify they fail** — `docker compose run --rm test pytest tests/unit/test_matrix_keys.py -k side_ -v`, expected FAIL for the first two.
- [ ] **Step 3: Implement** the wider `SIDE_PREFIX`; update the notes section.
- [ ] **Step 4: Run** `tests/unit/test_matrix_keys.py tests/unit/test_matrix.py`, expected PASS.
- [ ] **Step 5: Commit** `Remove "Side A -" prefixes without colon from combined values` with `Refs #60` and `Refs #104`.

### Task 3: Schema for reversible recording merges

**Files:**
- Create: `catalogue/db/migrations/016_recording_link.sql`
- Test: `tests/integration/catalogue/test_migrations.py`

**Interfaces:**
- Produces: table `recording_link (from_id bigint primary key references recording(id), into_id bigint not null references recording(id), origin text not null check (origin in ('evidence', 'decision')), evidence jsonb not null default '{}', linked_at timestamptz not null default now(), check (from_id <> into_id))`; index on `into_id`.
- Produces: `mention.own_recording_id bigint references recording(id)` (null = same as `recording_id`); partial index `where own_recording_id is not null`.

- [ ] **Step 1: Write the failing test** `test_recording_link_schema`: after migrating, insert two recordings, a link between them, a mention with `own_recording_id`; a link with `from_id = into_id` raises `CheckViolation`.
- [ ] **Step 2: Run** `docker compose run --rm test pytest tests/integration/catalogue/test_migrations.py -k recording_link -v`, expected FAIL.
- [ ] **Step 3: Write the migration** (header comment like 013: schema only, no backfill, what null means, link to the spec).
- [ ] **Step 4: Run**, expected PASS.
- [ ] **Step 5: Commit** `Add recording_link and mention.own_recording_id`.

### Task 4: Evidence classes and groups (pure)

**Files:**
- Create: `catalogue/recording_evidence.py`
- Test: `tests/unit/test_recording_evidence.py`

**Interfaces:**
- Produces:
  - `PERFORMER_ROLES = ("performer", "vocal", "instrumental", "ensemble", "conductor", "accompanist")`
  - `EVIDENCE_PERSON_METHODS = ("authority", "unique_name")`
  - `MAX_GROUP_SCOPES = 4`
  - `@dataclass(frozen=True) class PairEvidence: a: int; b: int; scope_a: str; scope_b: str; title: float; performer: bool; work: bool` (`a < b` are recording IDs = keys)
  - `classify(e: PairEvidence, title_threshold: float = TITLE_THRESHOLD) -> Literal["strong", "weak"] | None` — strong: `title >= threshold and (performer or work)`; weak: `title >= threshold` alone, or `performer and work`; else None.
  - `@dataclass(frozen=True) class Group: members: tuple[int, ...]; target: int; pairs: tuple[PairEvidence, ...]`
  - `plan_groups(strong: list[PairEvidence], mention_counts: dict[int, int]) -> tuple[list[Group], list[Group]]` — union of strong pairs; returns (merged, held_back). Held back: more than `MAX_GROUP_SCOPES` distinct scopes. Target: most mentions, ties lowest id.

- [ ] **Step 1: Write the failing tests**: `test_strong_needs_title_and_performer_or_work`, `test_title_alone_is_weak`, `test_performer_and_work_without_title_is_weak`, `test_performer_alone_is_nothing` (title 0.05, performer True → None); `test_chain_joins_into_one_group` (pairs 1–2, 2–3 → members (1, 2, 3)); `test_target_has_most_mentions_then_lowest_id` (counts {1: 2, 2: 5, 3: 5} → target 2); `test_group_over_scope_limit_is_held_back` (5 scopes → held_back).
- [ ] **Step 2: Run** `docker compose run --rm test pytest tests/unit/test_recording_evidence.py -v`, expected FAIL.
- [ ] **Step 3: Implement** (module docstring: the rules and why a shared person alone is weak, with the n+1 control numbers from the spec).
- [ ] **Step 4: Run**, expected PASS.
- [ ] **Step 5: Commit** `Classify recording pair evidence and plan merge groups`.

### Task 5: Evidence from the database

**Files:**
- Modify: `catalogue/recording_evidence.py`
- Test: `tests/integration/catalogue/test_recording_evidence_db.py`

**Interfaces:**
- Consumes: `PairEvidence`, `PERFORMER_ROLES`, `EVIDENCE_PERSON_METHODS` (Task 4); schema (Task 3).
- Produces:
  - `candidate_pairs(conn, *, after: int = 0, limit: int | None = None) -> list[tuple[int, int]]` — pairs of recording rows `(a, b)`, `a < b`, with equal `prefix`, `number`, `suffix`, `prefix <> ''`, `number <> ''`, different scope (`split_part(matrix_key, '|', 1)`), **different family** (sub-scopes of one family never pair; compare the part before `/`), both having at least one mention by `coalesce(own_recording_id, recording_id)`; ordered by `a`, `a > after` (resume cursor).
  - `pair_evidence(conn, pairs: list[tuple[int, int]]) -> list[PairEvidence]` — one set-based query per batch; mentions of a key = `coalesce(m.own_recording_id, m.recording_id) = key`; title = max `similarity()` of titles; performer = shared `person_id` with `role_category = any(PERFORMER_ROLES)` and `link_method = any(EVIDENCE_PERSON_METHODS)`; work = shared `work_id` with `status <> 'rejected'`.

- [ ] **Step 1: Write the failing tests** with `run_import` fixtures (pattern of `test_renormalize.py`): Decca 29012 "XXB 6993"-style pair is not needed here; use two labels without family, e.g. Victor `A 8346` "E lucevan le stelle" + HMV `A 8346` "Tosca: E lucevan le stelle": pair found, `title >= 0.15`. Further: `test_same_family_subscopes_never_pair`, `test_raw_keys_never_pair`, `test_recording_context_person_is_not_evidence` (shared person only via `recording_context` → `performer is False`), `test_evidence_uses_own_recording` (after moving B's mentions to A with `own_recording_id = B`, the pair (A, B) still gets B's titles).
- [ ] **Step 2: Run** `docker compose run --rm test pytest tests/integration/catalogue/test_recording_evidence_db.py -v`, expected FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run**, expected PASS.
- [ ] **Step 5: Commit** `Compute recording pair evidence from stored mentions`.

### Task 6: The merge-recordings job

**Files:**
- Create: `catalogue/merge_recordings.py`
- Modify: `catalogue/jobs.py` (command `merge-recordings [--dry-run] [--limit N] [--batch-size N]`, `--limit` needs `--dry-run` like `merge-discs`)
- Test: `tests/integration/catalogue/test_merge_recordings.py`, `tests/integration/catalogue/test_jobs.py`, `tests/integration/catalogue/web/` (redirect)

**Interfaces:**
- Consumes: Tasks 3–5.
- Produces: `merge_recordings(conn, *, batch_size: int = 5000, limit: int | None = None, dry_run: bool = False) -> dict` with keys `pairs, strong, weak, groups, held_back, merged, undone, moved_mentions`; module `main(argv)`.

Behaviour:
1. Walk `candidate_pairs` in batches, `pair_evidence`, `classify`; collect strong pairs; count weak ones (Progress over the pair count).
2. `plan_groups` → desired links `{from_id: into_id}` for every non-target member.
3. Diff with `recording_link where origin = 'evidence'`:
   - new or changed link: `update mention set recording_id = :into, own_recording_id = :from where coalesce(own_recording_id, recording_id) = :from and recording_id is distinct from :into`; upsert `recording_link` (evidence as JSON: title, performer, work per pair); upsert `recording_redirect (old_id = from, new_id = into)`.
   - stored link no longer desired: `update mention set recording_id = own_recording_id, own_recording_id = null where own_recording_id = :from`; delete the link; delete `recording_redirect where old_id = :from` only if row `from` has mentions again (else keep it, the old URL still leads somewhere).
   - also re-apply every desired link's mention move (idempotent update), so mentions that came back by `renormalize` or import are moved again.
4. One commit per batch of groups; `relink_recordings` for touched recordings; `refresh_figures` at the end (not in dry run); `import_run` note like `renormalize`.

- [ ] **Step 1: Write the failing tests**: `test_strong_pair_merges_and_redirects` (mentions on target, `own_recording_id` set, redirect row, link row); `test_weak_pair_is_not_merged`; `test_rerun_changes_nothing` (second run: merged = undone = moved_mentions = 0); `test_vanished_evidence_undoes_merge` (change one title so the pair is no longer strong → mentions back, link and redirect gone, row B keeps its ID); `test_dry_run_writes_nothing`; `test_old_url_redirects` (web client: `/recording/<B>` → redirect to A); jobs test for the command and the `--limit` check.
- [ ] **Step 2: Run** `docker compose run --rm test pytest tests/integration/catalogue/test_merge_recordings.py -v`, expected FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the new file, `test_jobs.py` and the web redirect test, expected PASS.
- [ ] **Step 5: Commit** `Add merge-recordings job for evidence merges across labels`.

### Task 7: Links respected by import, decisions, search and renormalize

**Files:**
- Modify: `catalogue/importers/flow.py` (`_get_recordings` / `_insert_mentions`, `apply_decisions`)
- Modify: `catalogue/web/queries/search.py:67`
- Modify: `catalogue/renormalize.py`
- Test: `tests/integration/catalogue/test_merge_recordings.py` (Review Focus 1–3, 5)

**Interfaces:**
- Consumes: `recording_link` (Task 3), `merge_recordings` (Task 6).
- Produces: `catalogue.merge_recordings.linked_target(conn, ids: Iterable[int]) -> dict[int, int]` (row id → `into_id`, only for linked rows), used by all three places.

Rules:
- Import: a mention whose key row is linked gets `recording_id = into_id`, `own_recording_id = row`.
- `apply_decisions`: a confirmed decision for a linked row puts the mention on `into_id` with `own_recording_id` = the decided row.
- Search: a key row that is linked matches the mentions of `into_id`.
- `renormalize`: before the first batch, undo all evidence links whose `from` or `into` row has stale mentions (mentions back to `own_recording_id`; links stay in the table so `merge-recordings` re-applies them with the same IDs). Its docstring and `docs/operations.md` say: after `renormalize`, run `merge-recordings`.

- [ ] **Step 1: Write the failing tests**: `test_import_after_merge_lands_on_target`, `test_hand_confirmed_mention_follows_merge_and_undo`, `test_matrix_search_finds_merged_key`, `test_renormalize_then_merge_keeps_groups_and_ids`.
- [ ] **Step 2: Run**, expected FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** these plus `test_renormalize.py`, `test_import_flow.py`, `tests/integration/catalogue/web`, expected PASS.
- [ ] **Step 5: Commit** `Follow recording links in import, decisions, search and renormalize`.

### Task 8: Reports: weak pairs, strong sample, conflicting keys

**Files:**
- Create: `catalogue/merge_recordings_report.py` (`python -m catalogue.merge_recordings_report --out DIR [--sample 50] [--seed N]`, read-only)
- Test: `tests/integration/catalogue/test_merge_recordings_report.py`

**Interfaces:**
- Consumes: `candidate_pairs`, `pair_evidence`, `classify`, `plan_groups`.
- Produces three CSV files in `--out`:
  - `weak_pairs.csv`: every weak pair and every member of a held-back group: key A, key B, scopes, title score, performer, work, reason.
  - `strong_sample.csv`: `--sample` random strong pairs; one row per mention of both keys: key, source, label, catalogue number, matrix value, title, performers (owner's format: real data rows side by side).
  - `conflicting_keys.csv`: keys (one recording row, prefix may be empty) whose mentions fall into label groups with no evidence between them (no similar title, no shared performer or work); columns: key, scope, label groups, mentions per group, sample titles; ranked by mentions. Known cases must appear: `gramophone||416|`, `gramophone||12853|u`, `columbia||37175|`, `lindstrom||7359|` (checked in the measurement task, not in the test).
- [ ] **Step 1: Write the failing test** with a fixture of one strong pair, one weak pair and one conflicting key; assert each file has the expected keys.
- [ ] **Step 2: Run**, expected FAIL. **Step 3: Implement.** **Step 4: Run**, expected PASS.
- [ ] **Step 5: Commit** `Report weak recording pairs, a strong sample and conflicting keys`.

### Task 9: Zonophone sub-series (gated)

**Files:**
- Modify: `catalogue/matrix_keys.py` (`matrix_scope`), `docs/catalogue-matrix-notes.md`
- Test: `tests/unit/test_matrix_keys.py`

- [ ] **Step 1: Research.** From the local sources (`D:\catalogue-data\literatur\`, notes "Local primary sources") and the conflict report: did Zonophone records use their own matrix numbering, and in which years? Count Zonophone mentions in `gramophone` keys that collide with G&T mentions and run the title test (`D:\catalogue-data\scripts\matrix_evidence.py`).
- [ ] **Step 2: Owner gate.** Show the owner the source, the numbers and 5 real cases (rows side by side). Without the owner's OK, stop here and note the result in #104; the task is done without code.
- [ ] **Step 3 (with OK): Write the failing test** `test_zonophone_has_own_subscope`: `derive_key("416", label="Zonophone", ...)` → key `gramophone/zonophone||416|`; G&T `416` stays `gramophone||416|`; plus the year condition if the sources give one.
- [ ] **Step 4: Implement** in `matrix_scope` (sub-scope `<family>/<name>` from the registry label and its children; family stays `gramophone` so the rules apply), document in the notes.
- [ ] **Step 5: Run** unit tests, expected PASS. **Commit** `Keep Zonophone matrices apart from G&T`.

### Task 10: Docs

**Files:**
- Modify: `docs/catalogue-matrix-notes.md` (new section "Matrix series across labels (normaliser version 7)": Lindström shape rule, take+dubbing, evidence classes with numbers, the anti-loop rule)
- Modify: `docs/operations.md` ("One-time rollout: matrix keys from the label registry" → add `merge-recordings` after `renormalize`, and the standing rule "after every `renormalize`, run `merge-recordings`")
- Modify: `README.md` (job list: `merge-recordings`)

- [ ] **Step 1: Write the docs** (no open to-dos; follow-ups link #128–#132).
- [ ] **Step 2: Commit** `Document matrix series rules and the merge-recordings job`.

### Task 11: Measure, calibrate, run locally (owner gates)

No code; results go into a comment on #104 (`Refs #104`), files under `D:\catalogue-data\reference\issue-104\part-a\`.

- [ ] **Step 1: Baseline before**: `D:\catalogue-data\reference\baseline-2026-12-11\v6\baseline.py` → `issue-104a-before`; Caruso "E lucevan le stelle" keys/recordings; Die tote Stadt keys; recordings total.
- [ ] **Step 2: Part-1 measurement**: Task 1 rule per label and series (count, title test) on a sample; Task 2 counts. Owner OK.
- [ ] **Step 3: Runtime**: `renormalize --dry-run --limit 10000` and `merge-recordings --dry-run --limit 10000`, extrapolated (local and staging ×2.3), in the issue. Check `pg_stat_activity` first.
- [ ] **Step 4: Calibration**: `merge_recordings_report` (on the current keys) — strong/weak per scope pair vs the n+1 control; 50-row strong sample to the owner. Also count strong pairs that are strong only through a role-less Discogs credit (risk from #109: release-level artists credited on every track); if they are more than a few percent, propose to exclude role-less Discogs credits from performer evidence. Owner OK on thresholds.
- [ ] **Step 5: Local run** (with the owner's OK): `catalog-keys` if `labels.csv` changed, `renormalize`, `merge-recordings`, then `person-names` (name-link context is each key's own recording, so a merge adds none: count `mention_person` rows by `link_method` before/after and check that `recording_context` does not grow because of the merges, a sanity check that the merge does not feed its own evidence; more name links across merged recordings belong to #129, carrying facts over marked as derived), then `disc-candidates` and `merge-discs` if the owner wants them now. Count the raw keys starting with "Side" before/after (Task 2b, #60).
- [ ] **Step 6: Baseline after** → `issue-104a-after`; Die tote Stadt expected 3 recordings (2 matrices plus the `H.1` key, #132); Caruso keys/recordings; comment on #104 with the before/after table.
- [ ] **Step 7: Fresh whole-branch review**, fix findings, PR with `Refs #104` and `Closes #60` (staging rollout of (b) and (a) together, per `docs/operations.md`). Comment on #103 with the strong pairs per scope pair (which labels share recordings) as input for the company list.
