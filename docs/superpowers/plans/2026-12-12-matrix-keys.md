# Matrix keys (issue #104, part b) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A matrix value that is the record's own catalogue number stops being a key, the key scope comes from the label registry, combined Discogs run-outs are keyed by the one matrix they contain, and all existing mentions get the new keys through a batched re-key job.

**Architecture:** A new module `catalogue/matrix_keys.py` wraps `normalize_matrix` with the three rules (`derive_key`). Importers, `link_unparsed`, the website's matrix lookup and `renormalize` call it with the label's registry match. The mention version becomes `6.<labels.csv digest>`, so `renormalize` (made batched and resumable) re-keys every mention once.

**Tech Stack:** Python 3, psycopg 3, PostgreSQL, pytest in Docker (`docker compose run --rm test ...`).

**Spec:** `docs/superpowers/specs/2026-12-12-matrix-keys-design.md`

## Global Constraints

- Every commit message names the issue: a line `Refs #104`, then `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Code, comments, docs in English.
- No migration in this plan (no schema change is needed). No mass update in a migration.
- No full run on the local `catalogue` database or staging without the owner's OK; the runtime estimate (Task 7) comes first. A pipeline job stays below 3 hours.
- Before any heavy query on the local `catalogue` DB: check `pg_stat_activity`; exploratory queries use `set statement_timeout = '60s'`.
- `labels.csv` is changed only with the owner's OK per label (Task 6 proposes, does not change).
- Conservative rules: when a rule is unsure, the value keeps today's key. A missed join is better than a false merge.
- Tests: targeted runs per task (`docker compose run --rm test pytest <path>`); the full suite once before the PR (Task 8). C: has ~12 GB free: no image rebuilds unless `requirements*.txt`/`Dockerfile` change.

## Review Focus

1. **Short catalogue numbers** (`15`, `29`, `511`): rule 1 must not fire unless the catalogue number has at least 3 digits; otherwise a matrix like `511A` on catalogue no. `511` is kept. Test in Task 2.
2. **Search and `/recording/by-matrix` after the scope change:** a typed "Victor 87044" must build the same `label:<id>` key as the stored one. Test in Task 4.
3. **Interrupted re-key:** a re-key stopped after some batches and started again must end with the same recordings as an uninterrupted run. Test in Task 5.
4. **Hand decisions across a merge:** a hand-confirmed mention on a recording that merges keeps its confirmed link (existing behaviour of `renormalize`, must survive batching). Test in Task 5.
5. **Placeholder labels** (`ZZ [Label unbekannt]`, empty): keys keep today's `generic:<raw text>` scope, so numbers without a label never join across labels. Test in Task 1.

---

### Task 1: Scope from the label registry

**Files:**
- Modify: `catalogue/matrix.py` (`normalize_matrix` signature, `MatrixKey.not_matrix`, `NORMALIZER_VERSION`)
- Modify: `catalogue/labels.py` (`Registry.match_id`)
- Create: `catalogue/matrix_keys.py`
- Test: `tests/unit/test_matrix_keys.py`, `tests/unit/test_matrix.py` (version assertion)

**Interfaces:**
- Produces:
  - `normalize_matrix(label: str | None, raw: str, *, family: str | None = None, scope: str | None = None) -> MatrixKey` — `family`/`scope` override the label-word lookup; without them behaviour is unchanged. The DG check stays on the label text.
  - `MatrixKey.not_matrix: bool = False`; `linkable` returns False when it is set.
  - `Registry.match_id(label_id: int) -> LabelMatch` (public form of `_match`).
  - `matrix_scope(match: LabelMatch, label: str | None) -> tuple[str, str]` → `(family, scope)`:
    family label → `(family, family)`; registry label without family → `("generic", f"label:{parent_id or label_id}")`; unknown → `(match.family or "generic", match.family or match.scope)`; placeholder (`match.scope is None`) → today's `("generic", "generic:<casefolded raw label>")`.
  - `derive_key(raw: str, *, label: str | None, catalog_no: str | None, match: LabelMatch, variants: Sequence[str] = ()) -> MatrixKey` (rule 2 only in this task; Tasks 2–3 extend it).
  - `matrix_normalizer_version(registry: Registry) -> str` → `f"{NORMALIZER_VERSION}.{registry.digest[:8]}"`; `NORMALIZER_VERSION = "6"`.

- [ ] **Step 1: Write failing tests** in `tests/unit/test_matrix_keys.py`, using `default_registry()`:
  - `test_registry_label_without_family_scopes_by_id`: `derive_key("EV 87044", label="Victor", ...)` and `label="victor"` give the same key, starting with `"label:14|"`.
  - `test_sublabel_scopes_by_parent`: "Victor Red Seal" (id 35, parent 14, no family) gets scope `label:14`, the same as "Victor".
  - `test_registry_family_applies_family_rules`: `"Odeon (LC 0015)"`, `"xxB 6993"` → key `lindstrom|B|6993|`.
  - `test_dnb_label_code_resolves`: `'"Gramola" Record (LC 0011)'` → scope `label:260`.
  - `test_unknown_label_scope_is_cleaned_name`: `"Foophon Records"` → scope `generic:foophon`.
  - `test_placeholder_label_keeps_raw_scope`: `"ZZ [Label unbekannt]"`, `"1234"` → `generic:zz [label unbekannt]|...` (today's form).
  - `test_version_includes_registry_digest`: `matrix_normalizer_version(reg).startswith("6.")`.
  - In `tests/unit/test_matrix.py`, change `assert NORMALIZER_VERSION == "5"` to `"6"`.

- [ ] **Step 2: Run** `docker compose run --rm test pytest tests/unit/test_matrix_keys.py tests/unit/test_matrix.py -q` — expect FAIL (module missing, version 5).

- [ ] **Step 3: Implement** the Produces block. `matrix_keys.py` imports from `matrix` and `labels` (`labels` already imports `matrix`; `matrix` must not import `labels`).

- [ ] **Step 4: Run** the same command — expect PASS; also `pytest tests/unit -q` — expect PASS.

- [ ] **Step 5: Commit** `Derive matrix key scope from the label registry`.

### Task 2: Rule 1 — own catalogue number is not a matrix

**Files:**
- Modify: `catalogue/matrix_keys.py`
- Test: `tests/unit/test_matrix_keys.py`

**Interfaces:**
- Consumes: Task 1.
- Produces: `is_catalog_number(value: str, catalog_no: str | None) -> bool`; `CATNO_PREFIX_LETTERS: frozenset[str] = frozenset()` (letters allowed before the number, e.g. Victor `D16358B`; stays empty until confirmed on a sample in Task 7). `derive_key` applies the rule: if `raw` is the catalogue number, the first variant that is not and is linkable gives the key (`MatrixKey.raw` = that variant); if none, a `MatrixKey(..., not_matrix=True)`.

Compact form: NFKC, casefold, letters and digits only. Match = compact value equals compact catalogue number, optionally followed by one side token (`a`, `b`, `1`, `2`); the catalogue number counts only with ≥ 3 digits. Also compare against the catalogue number with its leading letters removed when the value has none (`G.C.-7-52002` → `752002`), because Discogs prints label series letters only on the label.

- [ ] **Step 1: Write failing tests** (real values from the spec):
  - `@pytest.mark.parametrize` true cases: `("3196-B", "3196")`, `("24755-A", "24755")`, `("983-B", "983")`, `("10080-B", "10080")`, `("(52063)", "52063")`, `("7-52002", "G.C.-7-52002")`, `("87044. 1", "87044")`.
  - false cases: `("A 8346", "DA 112")`, `("511A", "51")` (too short), `("xxB 6993", "O-8613")`, `("16493B 9956", "16493")` (more than a side token), `("D16358B", "16358")` (prefix letters not confirmed yet), `("", "123")`, `("1234", None)`.
  - `test_catno_value_uses_variant`: `derive_key("10080-B", label="Decca", catalog_no="10080", match=..., variants=["L3154A"])` → key built from `"L3154A"`.
  - `test_catno_value_without_variant_is_not_linkable`: `derive_key("3196-B", label="Brunswick", catalog_no="3196", ...)` → `.linkable is False`.

- [ ] **Step 2: Run** `docker compose run --rm test pytest tests/unit/test_matrix_keys.py -q` — expect FAIL.
- [ ] **Step 3: Implement** `is_catalog_number` and the rule in `derive_key`.
- [ ] **Step 4: Run** — expect PASS.
- [ ] **Step 5: Commit** `Stop reading the record's own catalogue number as a matrix`.

### Task 3: Rule 3 — combined run-outs

**Files:**
- Modify: `catalogue/matrix_keys.py`
- Modify: `docs/catalogue-matrix-notes.md` (new section "Combined values (issue #104)": accepted shapes, removed marks, examples)
- Test: `tests/unit/test_matrix_keys.py`

**Interfaces:**
- Consumes: Tasks 1–2.
- Produces: `split_combined(raw: str, *, label: str | None, catalog_no: str | None, family: str, scope: str) -> MatrixKey | None` — called by `derive_key` only when the whole value does not parse (`key.number == ""`). Returns a key with `uncertain=True` and `raw` = the original value, or None (caller keeps the `raw:` key).

Algorithm (decided here; the builder only tunes the mark list from the sample in Task 7):
1. Remove a leading `Side <token>:`; remove marks `▽ ✲ * ~ ☆`, `Made in <word>`, `Mechan. Copt. <year>` / `Mech. Copt.` (case-insensitive, dots optional).
2. Split on whitespace into tokens; drop tokens that `is_catalog_number(token, catalog_no)`.
3. Candidates: every single token and every pair of adjacent tokens (letters-only token + token starting with a digit, e.g. `A 8346`), and the remaining tokens joined (for DG `7903 ½ GR 8`); parse each with `normalize_matrix(label, c, family=family, scope=scope)`; keep candidates with a number of ≥ 3 digits.
4. Accept only if all accepted candidates give one key, and every digit-bearing token is covered by an accepted candidate. Otherwise None.

- [ ] **Step 1: Write failing tests:**
  - `("7-52002 GT      A8346", "Gramophone Concert Record", "G.C.-7-52002")` → key `gramophone|A|8346|`, `uncertain`.
  - `("A8346 7-52002 ▽", "Gramophone Concert Record", "G. C.-7-52002")` → `gramophone|A|8346|`.
  - `("48215B     Mechan. Copt. 1938     7903 ½ GR 8     Made in Germany", "Polydor", "48215")` → scope `dg`, number `7903½`.
  - stays raw (`split_combined` → None): `("Side A: 7-*52002P A8346 2S8", 'Disque "Gramophone"', "DA-112")` (leftover `2S8`), `("A8346 87044", "His Master's Voice", "7-52002")` (two numbers, neither the catno), `("16493B 9956", "Starr", "16493")`.
  - `test_parsed_value_is_not_split`: `derive_key("xxB 6993", ...)` returns the plain parse (split never called on parsed values).
- [ ] **Step 2: Run** — expect FAIL.
- [ ] **Step 3: Implement** `split_combined` and the call in `derive_key`; write the notes section.
- [ ] **Step 4: Run** `pytest tests/unit -q` — expect PASS.
- [ ] **Step 5: Commit** `Key combined run-outs by the one matrix they contain`.

### Task 4: Use derive_key at import, in link_unparsed and on the website

**Files:**
- Modify: `catalogue/importers/model.py` (`MentionData.discogs_label_id: int | None = None`)
- Modify: `catalogue/importers/discogs.py` (set `discogs_label_id` from `labels[0]["id"]`)
- Modify: `catalogue/importers/flow.py` (`derive_pending` takes `registry`; `_insert_mentions` writes `matrix_normalizer_version(registry)`)
- Modify: `catalogue/link_unparsed.py`
- Modify: `catalogue/web/search_input.py`, `catalogue/web/queries/recordings.py`
- Modify: `tests/catalogue_web_data.py` (version), `tests/integration/catalogue/test_renormalize.py` (imports of `NORMALIZER_VERSION` where used as stored version)
- Test: `tests/integration/catalogue/test_import_flow.py`, `tests/unit/catalogue/web/test_web_search_input.py`, `tests/integration/catalogue/web/test_web_recording_query.py`

**Interfaces:**
- Consumes: `derive_key`, `matrix_normalizer_version`, `Registry.resolve`.
- Produces: `derive_pending(importer, record_id, external_id, payload, registry: Registry) -> list[_Pending]`; mention rows carry version `matrix_normalizer_version(default_registry())`. `link_unparsed` selects `catalog_no`, `matrix_variants` too and keys with `derive_key`.

Every other `normalize_matrix(label, raw)` call outside `matrix.py`/`matrix_keys.py`/`harvest/` becomes `derive_key(..., match=default_registry().resolve(label))`. `discogs._choose` keeps calling `normalize_matrix` (it only ranks values).

- [ ] **Step 1: Write failing tests:**
  - import flow: two DNB-style records, labels `"Victor (LC 0038)"` and Discogs `"Victor"` (with `discogs_label_id=61808`), same matrix `"EV 87044"` → one recording. A record whose only value is its catalogue number (`"3196-B"`, catno `"3196"`) → mention with `recording_id is None`.
  - search: `parse_query("Victor EV 87044").matrix_keys` contains the stored key (`label:14|EV|87044|`).
  - `recording_by_matrix(conn, "Victor", "EV 87044")` finds a recording stored with that key.
- [ ] **Step 2: Run** `docker compose run --rm test pytest tests/integration/catalogue/test_import_flow.py tests/unit/catalogue/web tests/integration/catalogue/web/test_web_recording_query.py -q` — expect FAIL.
- [ ] **Step 3: Implement** the Produces block and the call-site changes.
- [ ] **Step 4: Run** the same command plus `pytest tests/integration/catalogue/test_link_unparsed*.py tests/unit -q` — expect PASS.
- [ ] **Step 5: Commit** `Use registry-based matrix keys at import and on the website`.

### Task 5: Batched, resumable re-key job

**Files:**
- Modify: `catalogue/renormalize.py`
- Modify: `catalogue/jobs.py` (`renormalize` job: pass `--batch-size`, `--limit`, `--dry-run` through to `renormalize.main(argv)`)
- Test: `tests/integration/catalogue/test_renormalize.py`

**Interfaces:**
- Consumes: `derive_key`, `matrix_normalizer_version`, `Registry.match_id`.
- Produces:
  - `renormalize(conn, *, registry: Registry | None = None, version: str | None = None, batch_size: int = 2000, limit: int | None = None, dry_run: bool = False, key_for: Callable[[dict], MatrixKey] | None = None) -> dict` — same result dict as today plus `"batches"`. `key_for(row)` defaults to `derive_key` on the row's `matrix_raw`, `label`, `catalog_no`, `matrix_variants` and the match (`registry.match_id(label_id)` when the record has a `record_issue` row with `label_raw` = the mention's label, else `registry.resolve(label)`). Tests pass a fake `key_for` instead of today's `normalize` parameter.
  - CLI: `python -m catalogue.renormalize [--batch-size N] [--limit N] [--dry-run]`, `main(argv: list[str] | None = None)`; the job `python -m catalogue.jobs renormalize` takes the same flags.

Batching: each batch = up to `batch_size` recordings that still have a stale mention, selected fresh each time (`select distinct recording_id from mention where normalizer_version <> %s and recording_id is not null order by 1 limit %s`; not by cursor, because merges move stale mentions to lower IDs), then all their stale mentions plus members, planned and applied with today's `_plan`/merge/split code, `relink_recordings` on the touched set, commit. After that, stale mentions without a recording in batches by mention id. `Progress("renormalize", total stale mentions)`. `--dry-run` rolls back every batch (for the runtime estimate). `--limit` caps mentions looked at. `refresh_figures` once at the end (not in dry run). `import_run` note: one row per run with totals, merge/split notes capped at 1,000 lines.

- [ ] **Step 1: Adapt existing tests** to `key_for` and add failing ones:
  - `test_batches_give_same_result_as_one_batch`: fixture with merges and splits; `batch_size=1` vs `batch_size=1000` on two fresh DBs → same mention→recording grouping.
  - `test_interrupted_run_resumes`: `limit` stops after the first batch; second call finishes; result equals uninterrupted.
  - `test_hand_confirmed_survives_merge_across_batches`: confirmed `link_decision` on a recording that merges in a later batch keeps the mention on the surviving recording.
  - `test_dry_run_writes_nothing`: versions and recordings unchanged after `dry_run=True`.
  - `test_catno_mention_loses_recording`: mention `"3196-B"` with catno `"3196"` ends with `recording_id is None`, its old recording gone or redirected.
- [ ] **Step 2: Run** `docker compose run --rm test pytest tests/integration/catalogue/test_renormalize.py -q` — expect FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** — expect PASS.
- [ ] **Step 5: Commit** `Re-key mentions in resumable batches with progress`.

### Task 6: Read-only effect report and label proposal

**Files:**
- Create: `catalogue/matrix_keys_report.py` (`python -m catalogue.matrix_keys_report OUT_DIR [--limit N]`)
- Test: `tests/integration/catalogue/test_matrix_keys_report.py`

**Interfaces:**
- Consumes: `derive_key`, the `key_for` row query of Task 5 (import and reuse it, do not copy).
- Produces: read-only (`set transaction read only`), writes to `OUT_DIR`:
  - `summary.csv`: recordings today vs after (total, per family/scope kind), mentions losing their recording, raw keys resolved by rule 3, rule hit counts.
  - `cases.csv`: Caruso "E lucevan le stelle" and Tote Stadt (Lehmann/Tauber, xxB 6993/6995) keys before/after.
  - `new_merges_sample.csv`: 50 random new key groups that join mentions of ≥ 2 old recordings, with label, catalogue no., raw value, title per mention (owner reviews real rows).
  - `label_candidates.csv`: registry labels without family by number of generic mentions, with example matrices, for the owner's family decision (Gramola LC 0011, Disco "Grammofono" LC 0006, La Voz de su Amo LC 0004, La voce del padrone first).
  - `catno_prefix_letters.csv`: letters before an own catalogue number (`D16358B`) with counts and examples, for `CATNO_PREFIX_LETTERS`.
- [ ] **Step 1: Write a failing test** on a small fixture DB: report runs, `summary.csv` shows one fewer recording after for two Victor spellings, `new_merges_sample.csv` lists them.
- [ ] **Step 2: Run** — expect FAIL. **Step 3: Implement.** **Step 4: Run** — expect PASS.
- [ ] **Step 5: Commit** `Add read-only report of the matrix key change`.

### Task 7: Measure before any full run (stop for the owner)

No code; results go into an issue comment on #104.

- [ ] **Step 1:** Check `pg_stat_activity` on the local `catalogue` DB; check free space on C:.
- [ ] **Step 2:** Run the report in the catalogue container on the full data (read-only) into `D:\catalogue-data\reference\issue-104\report\`; note its runtime.
- [ ] **Step 3:** Runtime estimate: `python -m catalogue.renormalize --dry-run --limit 10000`; extrapolate to all stale mentions (~1.08 M); compare with the 3-hour limit.
- [ ] **Step 4:** Baseline before: run `baseline.py` (MSYS_NO_PATHCONV=1, catalogue container) into `D:\catalogue-data\reference\baseline-2026-12-11\issue-104-before\`.
- [ ] **Step 5:** Post in #104: summary numbers, both cases, runtime estimate, link to the sample files' location; ask the owner (a) to review `new_merges_sample.csv` with the rows shown in the comment, (b) to decide families per label from `label_candidates.csv`, (c) to confirm prefix letters. **Stop here until the owner answers.**

### Task 8: After the owner's OK — labels, local run, PR

- [ ] **Step 1:** Apply the approved families/prefix letters (`labels.csv`, `CATNO_PREFIX_LETTERS`) with tests for the approved cases (Caruso `A 8346` on Gramola and on `gramophone` → one key). Commit `Assign matrix families to approved labels`.
- [ ] **Step 2:** Full suite: `docker compose run --rm test` — expect all green.
- [ ] **Step 3:** With the owner's OK: `python -m catalogue.renormalize` on the local DB (progress in the log).
- [ ] **Step 4:** Baseline after into `issue-104-after`; re-run the report's `cases.csv` part; post before/after in #104. Note in the comment whether `disc-candidates` should be re-run (it reads recording IDs).
- [ ] **Step 5:** Add the rollout steps (deploy, then `renormalize` once) to `docs/operations.md`; push the branch, open a PR with `Refs #104` (part (a) still open).
