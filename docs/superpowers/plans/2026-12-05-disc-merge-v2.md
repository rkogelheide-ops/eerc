# Disc merge v2 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `merge-discs` also merges the same disc across copies and sources: same catalogue key (label family + number) and both sides agree.

**Architecture:** A new pure module `catalogue/disc_copies.py` compares and groups *units* (a v1 side group, or a single record). `catalogue/disc_merge.py` reads all four sources, builds units from the v1 grouping, loads their keys and sides in SQL, and feeds the combined groups to the unchanged survivor/redirect machinery. The disc page groups statements into sides with the same identities.

**Tech Stack:** Python 3.12, psycopg 3, PostgreSQL, Flask/Jinja, pytest (Docker: `docker compose run --rm test pytest <path>`).

**Spec:** `docs/superpowers/specs/2026-12-05-disc-merge-v2-design.md` (builds on `docs/superpowers/specs/2026-12-05-disc-merge-design.md`).

## Global Constraints

- Project language English (code, comments, docs, commits). Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Disc key: `coalesce(family, 'label:' || label_id) || '#' || catalog_body` from `record_issue` with `kind = 'disc'`, `uncertain = false`, `catalog_body not like 'raw:%'`, and `family is not null or label_id is not null`.
- Side identities: `("r", recording_id)` and `("k", scope_free)` where `scope_free` = the recording's `matrix_key` after its first `|`; no `("k", …)` identity when `scope_free` starts with `raw:`.
- Join rule: both units have ≥ 2 side classes, every class has an identity, and every class of each unit agrees with a class of the other.
- Unmerged reasons (exact strings): `not_comparable`, `one_side`, `different`, `side_count`, `decision`, `several_numbers`, `key_too_large`. v1 reasons `size`, `cross_label`, `decision` stay.
- A group merges only if one disc key is common to all its units, unless a hand-confirmed decision joined it.
- Survivor, `own_disc_id`, per-batch redirects, `sync_redirects`, `refresh_figures`, `--dry-run`, `--limit` needs `--dry-run`: unchanged from v1.
- No migration needed (no schema change). No full run (local or staging) without the owner's OK; no Azure workflow without the owner's OK.
- Exploratory queries on the local `catalogue` DB set `statement_timeout`; check `pg_stat_activity` before heavy ones.
- Tests in a parallel session: `docker compose -p eerc-<name> run --rm test ...`.

## Review Focus

1. A Discogs release with two disc keys bridging two issues of the same coupling → `several_numbers`, not merged (Task 1 test `test_unit_with_two_numbers_does_not_chain_issues`).
2. Several DNB copies of one side inside one unit count as one side, so a 4-record DNB unit (two copies × two sides) joins a 2-side Discogs unit (Task 1 test `test_copies_of_a_side_count_once`).
3. A key held by hundreds of units (number reuse, prefix-less numbers) must not blow up runtime → `key_too_large` (Task 1 test `test_oversized_key_is_reported`).
4. Re-running after a v2 merge moves nothing (Task 2 test `test_second_run_writes_nothing_with_copies`).
5. A merged DNB+Discogs disc whose sides have different recording ids shows two side blocks, not four (Task 3 test `test_sides_join_on_scope_free_matrix_key`).

---

### Task 1: Pure comparison and grouping (`catalogue/disc_copies.py`)

**Files:**
- Create: `catalogue/disc_copies.py`
- Test: `tests/unit/catalogue/test_disc_copies.py`

**Interfaces:**
- Produces:
  - `Identity = tuple[str, object]` (`("r", int)` or `("k", str)`)
  - `@dataclass(frozen=True) class Unit: records: tuple[int, ...]` (sorted record ids), `keys: frozenset[str]`, `sides: tuple[frozenset[Identity], ...]` (one per mention, may be empty)
  - `side_classes(sides: Iterable[frozenset[Identity]]) -> list[frozenset[Identity]]` — union of sides sharing an identity; empty sides stay separate classes.
  - `compare(a: Unit, b: Unit) -> str` — `"join"` or one of `not_comparable`, `side_count`, `different`, `one_side`.
  - `MAX_KEY_UNITS = 200`
  - `@dataclass(frozen=True) class CopyGrouping: merged: list[tuple[int, ...]]` (unit indices, sorted, list sorted by first), `unmerged: dict[str, list[tuple[int, ...]]]` (reason → unit-index tuples: pairs for the pair reasons, groups for `decision`/`several_numbers`, the key's units for `key_too_large`)
  - `group_copies(units: Sequence[Unit], rejected: set[frozenset[int]], confirmed: set[frozenset[int]]) -> CopyGrouping` — decisions are record-id pairs.

`compare` order: `not_comparable` if either unit has < 2 classes or a class without identity; `join` if mutual cover; `side_count` if one covers the other; `different` if no class agrees; else `one_side`.

`group_copies`: bucket unit indices by key (a unit in several buckets); a bucket with more than `MAX_KEY_UNITS` units is reported once under `key_too_large` and skipped; compare each pair in a bucket once (a pair sharing two keys is compared once); a pair with a rejected record pair between the units is reported under `decision` and gets no edge; a confirmed record pair between two units adds an edge marked confirmed. Union-find over edges; a component containing a rejected pair (any two of its units) → `decision`; without a confirmed edge and with an empty key intersection → `several_numbers`; else merged.

- [ ] **Step 1: Write the failing tests**

```python
from catalogue.disc_copies import MAX_KEY_UNITS, Unit, compare, group_copies, side_classes

def u(records, keys, *sides):
    return Unit(tuple(records), frozenset(keys), tuple(frozenset(s) for s in sides))

A = {("r", 1), ("k", "KI|1067|")}; B = {("r", 2), ("k", "KI|1068|")}

def test_same_sides_join(): assert compare(u([1], ["k"], A, B), u([2], ["k"], {("k", "KI|1067|")}, {("r", 2)})) == "join"
def test_one_agreeing_side_is_another_coupling(): assert compare(u([1], ["k"], A, B), u([2], ["k"], A, {("r", 9)})) == "one_side"
def test_no_agreeing_side(): assert compare(u([1], ["k"], A, B), u([2], ["k"], {("r", 8)}, {("r", 9)})) == "different"
def test_side_without_identity_is_not_comparable(): assert compare(u([1], ["k"], A, set()), u([2], ["k"], A, B)) == "not_comparable"
def test_single_side_is_not_comparable(): assert compare(u([1], ["k"], A), u([2], ["k"], A, B)) == "not_comparable"
def test_album_with_more_sides(): assert compare(u([1], ["k"], A, B), u([2], ["k"], A, B, {("r", 5)}, {("r", 6)})) == "side_count"
def test_copies_of_a_side_count_once():
    dnb = u([1, 2, 3, 4], ["k"], {("r", 1)}, {("r", 2)}, {("r", 1), ("k", "KI|1067|")}, {("r", 2)})
    assert len(side_classes(dnb.sides)) == 2
    assert compare(dnb, u([5], ["k"], A, B)) == "join"
def test_unit_with_two_numbers_does_not_chain_issues():
    g = group_copies([u([1], ["x"], A, B), u([2], ["x", "y"], A, B), u([3], ["y"], A, B)], set(), set())
    assert g.merged == [] and g.unmerged["several_numbers"] == [(0, 1, 2)]
def test_copies_with_shared_key_merge():
    g = group_copies([u([1], ["x"], A, B), u([2], ["x"], A, B), u([3], ["x", "y"], A, B)], set(), set())
    assert g.merged == [(0, 1, 2)]
def test_rejected_pair_keeps_group_apart():
    g = group_copies([u([1], ["x"], A, B), u([2], ["x"], A, B), u([3], ["x"], A, B)], {frozenset((1, 3))}, set())
    assert g.merged == [] and (0, 1, 2) in g.unmerged["decision"]
def test_confirmed_pair_joins_without_rule():
    g = group_copies([u([1], ["x"], A), u([2], ["y"], B)], set(), {frozenset((1, 2))})
    assert g.merged == [(0, 1)]
def test_oversized_key_is_reported():
    units = [u([i], ["x"], A, B) for i in range(MAX_KEY_UNITS + 1)]
    g = group_copies(units, set(), set())
    assert g.merged == [] and len(g.unmerged["key_too_large"]) == 1
def test_pair_reasons_are_reported():
    g = group_copies([u([1], ["x"], A, B), u([2], ["x"], A, {("r", 9)})], set(), set())
    assert g.unmerged["one_side"] == [(0, 1)]
```

- [ ] **Step 2: Run to verify they fail**
Run: `docker compose run --rm test pytest tests/unit/catalogue/test_disc_copies.py -q` — Expected: ImportError.
- [ ] **Step 3: Implement `catalogue/disc_copies.py`** with a module docstring citing the spec section "The rule".
- [ ] **Step 4: Run to verify they pass** (same command) — Expected: all pass.
- [ ] **Step 5: Commit** `git commit -m "Add disc copy comparison and grouping"`

### Task 2: Integrate into the `merge-discs` job

**Files:**
- Modify: `catalogue/disc_merge.py` (`SIDES_SQL`, `plan`, `Plan`, `build` counts, `report`, docstring)
- Test: `tests/integration/catalogue/test_disc_merge_copies.py` (new; reuse helpers from `test_disc_merge_job.py` by import or copy)

**Interfaces:**
- Consumes: Task 1 (`Unit`, `group_copies`, `CopyGrouping`).
- Produces:
  - `load_sides` returns records of **all** sources (`Side.source` any code; `order_no` None outside SLUB). `group_sides` stays same-source and link-based, so BnF/Discogs records only enter v1 through same-source confirmed decisions.
  - `CROSS_DECISIONS_SQL` / `load_cross_decisions(conn) -> tuple[set[frozenset[int]], set[frozenset[int]]]`: decisions with `source_a <> source_b`.
  - `load_units(conn, sides: dict[int, Side], grouping: Grouping) -> list[Unit]`: one unit per v1 merged group, one per remaining record; keys and side identities read in SQL (record_issue and mention ⟕ recording) for all records at once, assembled in Python.
  - `Plan` gains `units: list[Unit]` and `copies: CopyGrouping`; `Plan.groups: list[tuple[int, ...]]` = record groups after both stages (v1 groups not touched by v2, plus the record union of each v2 merged unit group); `desired = assign_discs(sides, groups)`.
  - `build` counts: `merged_groups` keyed by sorted source mix (`"dnb"`, `"dnb+discogs"`, …); new `copy_unmerged: dict[str, int]`; existing keys stay.
  - `report` adds "Merged across copies and sources" (by source mix) and "Not merged across copies, by reason" with up to 20 examples per reason (rows of all records of the units), and a "Reference cases" table listing the disc ids of records given by `REFERENCE_RECORDS: dict[str, list[tuple[str, str]]]` (case name → (source code, external_id)); the builder fills it from the spec's reference cases by querying the local DB (disc ids in the spec → their records' external ids).

- [ ] **Step 1: Write failing integration tests** (catalogue_db fixture; insert `recording` rows with `matrix_key`, `mention.recording_id`, `record_issue` with `family`/`catalog_body`):
  - `test_dnb_and_discogs_copies_become_one_disc`: DNB pair (777 link, family `gramophone`, body `DA|1488|`, recordings 1/2) + Discogs release (same family/body, recordings 1/2) → all three records on one disc; v1 survivor kept.
  - `test_sides_agree_on_scope_free_matrix_key`: BnF record with recordings keyed `generic:odéon|KI|1067|`/`…|KI|1068|`, Discogs with `lindstrom|KI|1067|`/`lindstrom|KI|1068|`, same family+body → one disc.
  - `test_other_coupling_under_same_number_stays_apart`: one shared side only → two discs; dry-run counts `copy_unmerged["one_side"] == 1`.
  - `test_raw_matrix_side_is_not_comparable`: one side keyed `decca|raw:SideABSWS551` → separate, reason `not_comparable`.
  - `test_second_run_writes_nothing_with_copies`: second real run → `records_moved == records_returned == 0`, redirects unchanged.
  - `test_cross_source_rejection_undoes_copy_merge`: after a merge, `record_disc_decision(... 'rejected' ...)` between DNB and Discogs record → next run returns the Discogs record to its own disc.
  - `test_report_lists_copy_reasons`: report contains `## Merged across copies and sources` and `### one_side`.
- [ ] **Step 2: Run to verify they fail**: `docker compose run --rm test pytest tests/integration/catalogue/test_disc_merge_copies.py -q`.
- [ ] **Step 3: Implement.** Keep v1 behaviour for DNB/SLUB unchanged; existing tests in `tests/unit/catalogue/test_disc_merge.py` and `tests/integration/catalogue/test_disc_merge_*.py` must stay green.
- [ ] **Step 4: Run** the new file plus `tests/unit/catalogue/test_disc_merge.py tests/integration/catalogue/test_disc_merge_job.py tests/integration/catalogue/test_disc_merge_links.py` — all pass.
- [ ] **Step 5: Commit** `git commit -m "Merge copies of one disc across sources in merge-discs"`

### Task 3: Disc page shows each side once

**Files:**
- Modify: `catalogue/web/model.py` (`Statement.side_key: str | None = None`), `catalogue/web/queries/recordings.py` (`load_statements`: left join `recording`, side_key = scope-free matrix key, None for `raw:`), `catalogue/web/sides.py` (`record_layout` groups by connected identities)
- Test: `tests/unit/catalogue/web/test_web_sides.py`, `tests/integration/catalogue/web/test_web_disc_page.py`

**Interfaces:**
- Consumes: Global Constraints "Side identities".
- Produces: `record_layout` puts two statements in one block when they share `recording_id` or `side_key`; statements with neither fall back to the existing key order (matrix text, side, mention). Block order = order of each block's first statement.

- [ ] **Step 1: Write failing tests**
  - unit `test_sides_join_on_scope_free_matrix_key`: statements (rec 10, side_key `KI|1067|`), (rec 11, side_key `KI|1067|`), (rec 12, `KI|1068|`), (rec 13, `KI|1068|`) → 2 blocks.
  - unit `test_side_key_chains_recordings`: (rec 10, key a), (rec 11, key a), (rec 11, key None) → 1 block.
  - integration `test_merged_multi_copy_disc_title_and_sides`: a disc with two DNB copies of sides A and B (titles "A", "B") and one Discogs release → page title `"A · B"`, the disc list title (via `joined_titles`) equal, two side blocks.
- [ ] **Step 2: Run to verify they fail**: `docker compose run --rm test pytest tests/unit/catalogue/web/test_web_sides.py tests/integration/catalogue/web/test_web_disc_page.py -q`.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the same command plus `tests/integration/catalogue/web/` — all pass.
- [ ] **Step 5: Commit** `git commit -m "Group disc page sides by recording or scope-free matrix key"`

### Task 4: Runtime estimate, docs

**Files:**
- Modify: `docs/operations.md` (new section "One-time rollout: disc merge v2" next to v1's), `catalogue/disc_merge.py` docstring if not done
- Create: `docs/catalogue-disc-merge-v2-report.md` (filled after the owner-approved local dry run)

- [ ] **Step 1: Measure the new reads on a sample.** With `set statement_timeout = '120s'` and after checking `pg_stat_activity`, time the key and side queries of `load_units` restricted to 10,000 record ids (`explain (analyze, buffers)` or wall time), and time `group_copies` on the units of those records. Extrapolate to all records (`select count(*) from source_record`) and add v1's local real run (~3 min) and staging (866 s). Write the numbers into `docs/operations.md`.
- [ ] **Step 2: Write the operations section**: order (local dry run → PR → staging dry run → staging real run → local real run), each step with the owner's OK, commands (`gh workflow run catalogue-job.yml -f command=merge-discs -f dry_run=true|false`), the estimate, what to check in the report (reference cases, reason counts).
- [ ] **Step 3: Full suite**: `docker compose run --rm test` — all pass (check `pg_stat_activity` and that no `eerc-catalogue-run-*` is running first).
- [ ] **Step 4: Commit** `git commit -m "Document disc merge v2 rollout and runtime"`
- [ ] **Step 5: Stop and ask the owner** for the local dry run (`docker compose run --rm catalogue python -m catalogue.jobs merge-discs --dry-run`), with the estimate. After it: put the report into `docs/catalogue-disc-merge-v2-report.md`, check the reference cases, commit.
