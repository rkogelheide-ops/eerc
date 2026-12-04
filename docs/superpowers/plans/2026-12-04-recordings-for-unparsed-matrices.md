# Recordings for Unparsed Matrices Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Mentions with a matrix the rules cannot parse get a recording keyed by their cleaned raw value.

**Architecture:** `MatrixKey` gets a compact raw key and a `linkable` property; import and `renormalize` use `linkable` instead of `number`; a batched job `link-unparsed` backfills existing mentions.

**Tech Stack:** Python 3, psycopg, PostgreSQL, pytest in Docker.

**Spec:** `docs/superpowers/specs/2026-12-04-recordings-for-unparsed-matrices-design.md`

## Global Constraints

- Raw key: `f"{scope}|raw:{compact}"`, compact = NFC, every whitespace character and "." removed, case kept.
- Linkable: `number` non-empty, or compact contains at least one digit.
- No mention without a matrix (`matrix_raw = ''`) and no hand-rejected mention (`link_status = 'rejected'`) gets a recording.
- No `NORMALIZER_VERSION` bump; no backfill in a migration (AGENTS.md); job batches of 10,000, one commit each, `catalogue.progress.Progress`.
- Tests: `docker compose run --rm test python -m pytest <path> -q`. No full local data run without the owner's OK.

## Review Focus

- Two sources writing the same unparsed matrix alike on the same label end up on one recording, then go through the normal title check (`relink_recordings`).
- Same raw value on two different unknown labels stays apart (scope differs).
- A later rule that parses the value: `renormalize` moves the mentions to the parsed key and the raw-key recording redirects.
- Repeat run of `link-unparsed` changes nothing.
- Discogs `_choose` still prefers a parsed value over an unparsed one.

---

### Task 1: Raw key and `linkable`

**Files:**
- Modify: `catalogue/matrix.py` (`MatrixKey.key`, new `MatrixKey.linkable`)
- Test: `tests/unit/test_matrix.py`

**Interfaces:**
- Produces: `MatrixKey.linkable -> bool` (property); `MatrixKey.key` for unparsed values `"{scope}|raw:{compact}"`.

- [ ] **Step 1: Failing tests** `test_raw_key_ignores_spaces_and_dots`: `normalize_matrix("Homocord", "T. M 52462").key == normalize_matrix("Homocord", "T.M.52462").key == "generic:homocord|raw:TM52462"`; `test_raw_key_keeps_label_scope`: keys for labels "Homocord" and "Kristall" with "T. M 52462" differ; `test_linkable`: parsed key linkable, "T. M 52462" linkable, "", "-", "   ", "A / B" not linkable.
- [ ] **Step 2:** Run `tests/unit/test_matrix.py`, expect FAIL.
- [ ] **Step 3:** Implement in `catalogue/matrix.py`; update the comment on the raw fallback (it now creates a recording, merged only with an identical cleaned value).
- [ ] **Step 4:** Run `tests/unit`, expect PASS.
- [ ] **Step 5:** Commit `Give unparsed matrix values a compact raw key`.

### Task 2: Import and renormalize create raw-key recordings

**Files:**
- Modify: `catalogue/importers/flow.py` (`_merge_equal_keys`, `_insert_mentions`, `_import_batch`: `k.number` -> `k.linkable`), `catalogue/renormalize.py` (`_plan`, `key_objects`, "now parse" loop: `k.number` -> `k.linkable`)
- Test: `tests/integration/catalogue/test_import_flow.py`, `tests/integration/catalogue/test_renormalize.py`

**Interfaces:**
- Consumes: `MatrixKey.linkable` (Task 1).

- [ ] **Step 1: Failing tests**
  - Replace `test_unparseable_matrix_stays_unlinked` by `test_unparsed_matrix_gets_raw_recording`: mentions "", "-", "   " keep `recording_id is None`; "L Be 10110-5-0" (or another value the rules cannot parse; assert `not normalize_matrix(label, v).number` in the test) gets a recording whose `matrix_key` contains `|raw:` and `number = ''`, mention `matrix_uncertain` true.
  - `test_same_unparsed_matrix_from_two_sources_shares_recording`: same label, "T. M 52462" and "T.M.52462" in two records -> one recording.
  - `test_renormalize_moves_raw_recording_to_parsed_key`: import a raw-key mention, then run `renormalize(conn, normalize=<stub that parses this value>, version="test")`; the mention's recording has the parsed key and `recording_redirect` or a rename keeps the old ID resolving (`select` via the web helper or check `recording.id` unchanged with new `matrix_key`).
- [ ] **Step 2:** Run both files, expect FAIL.
- [ ] **Step 3:** Implement the replacements.
- [ ] **Step 4:** Run `tests/integration/catalogue/test_import_flow.py tests/integration/catalogue/test_renormalize.py tests/integration/catalogue/web`, expect PASS (web tests may assume unlinked unparsed sides: fix those to the new behaviour, noting each in the ledger).
- [ ] **Step 5:** Commit `Create recordings for unparsed matrix values on import and renormalize`.

### Task 3: Job `link-unparsed`

**Files:**
- Create: `catalogue/link_unparsed.py` (`backfill(conn, batch_size: int = 10_000, limit: int | None = None) -> int`, `main(argv)` with `--limit`, `--batch-size`, pipeline lock, `refresh_figures` if anything changed)
- Modify: `catalogue/jobs.py` (command `link-unparsed`), `.github/workflows/catalogue-job.yml` (option + comment line), `docs/operations.md` (rollout step with runtime), `README.md` if it lists jobs
- Test: `tests/integration/catalogue/test_link_unparsed.py`

**Interfaces:**
- Consumes: `normalize_matrix`, `MatrixKey.linkable`, `flow._get_recordings`, `flow.relink_recordings`.

- [ ] **Step 1: Failing tests:** `test_backfill_links_unparsed_mentions` (mentions inserted with `recording_id null` and an unparsed matrix get the raw-key recording; empty matrix and `link_status = 'rejected'` stay null); `test_backfill_is_resumable_and_idempotent` (`limit=1` links one, a second full run links the rest, a third returns 0); `test_jobs_lists_link_unparsed` (parser accepts `link-unparsed`).
- [ ] **Step 2:** Run, expect FAIL.
- [ ] **Step 3:** Implement: select candidate mentions by id range (`recording_id is null and matrix_raw <> '' and link_status is distinct from 'rejected'`), normalise, keep linkable ones, get/create recordings, update mentions, `relink_recordings` on the touched IDs, commit per batch, `Progress("link-unparsed", total)`.
- [ ] **Step 4:** Run the new test file plus `test_jobs.py`, expect PASS.
- [ ] **Step 5: Runtime (needs owner OK, writes to the local DB):** check `pg_stat_activity`, run `python -m catalogue.link_unparsed --limit 10000` in the catalogue container, extrapolate to the 205k candidates, write the numbers into `docs/operations.md`. If the extrapolation exceeds 3 h, stop and report.
- [ ] **Step 6:** Commit `Add link-unparsed job for existing mentions`.

### After all tasks

Full web + integration tests, one fresh reviewer on the branch, PR. Staging: deploy, then `link-unparsed` as a catalogue job (owner OK).
