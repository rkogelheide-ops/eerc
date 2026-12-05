# Disc merge v1 (sides of one disc) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Put the DNB and SLUB records that are sides of one physical disc onto one disc, reversibly, and show merged discs correctly.

**Architecture:** A new job `merge-discs` (`catalogue/disc_merge.py`) reads side links from the stored payloads (DNB MARC 777 `$w`, SLUB shelfmarks), groups records in Python, picks a stable survivor disc per group, writes only changed `source_record.disc_id` / `own_disc_id`, and keeps `disc_redirect` one hop. The website joins side titles for per-side sources and puts each side's own listen link on its row.

**Tech Stack:** Python 3.12, psycopg 3, PostgreSQL, Flask/Jinja, pytest (unit, integration, e2e with Playwright), all run via `docker compose run --rm test`.

**Spec:** `docs/superpowers/specs/2026-12-05-disc-merge-design.md`

## Global Constraints

- Migration `013_disc_merge.sql` is schema only: `alter table source_record add column own_disc_id bigint references disc(id);` No backfill, no mass update.
- The job runs under `pipeline_lock`, writes only records whose `disc_id` changes, batches with one commit per batch, logs with `catalogue.progress.Progress`.
- `disc` rows are never deleted. Redirects always point to the current survivor (one hop).
- Side links are read from **all** records (public or not); group membership does not depend on being public.
- A group merges only with exactly two records; DNB pairs whose records both have registered labels and share none stay apart; a `rejected` hand decision keeps two records apart; SLUB groups > 2 are split by equal Bestellnummer and parts of exactly two merge; DNB groups > 2 stay apart.
- Per-side sources (title joined with " / "): `dnb`, `slub`. Side order: catalogue number, then matrix, then external ID.
- No full run on the local `catalogue` DB without the owner's OK. Before any query on it, check `pg_stat_activity`; exploratory queries set `statement_timeout`.
- Project language English; German translations maintained for any new UI string (`pybabel` command in README).
- Tests: `docker compose run --rm test pytest <path>`; a parallel session uses `-p eerc-<name>`.

## Review Focus

1. A DNB 777 link to an external ID that does not exist in the data → no link, counted as `missing_target` in the report (Task 2 test `test_dnb_link_to_missing_record_is_counted`).
2. Re-running the job after a merge → zero writes, same redirects (Task 4 test `test_second_run_writes_nothing`).
3. Undo: a `rejected` decision on a merged pair → both records back on their own discs, redirect removed, URL of each own disc answers 200 (Task 4 test `test_rejected_decision_undoes_merge`).
4. A withdrawn side of a merged pair → the public side stays on the shared disc, no redirect change (Task 4 test `test_withdrawn_side_keeps_pair_merged`).
5. A merged disc page where only one side has a digitised copy → only that side's row shows Listen (Task 5 test `test_listen_link_only_on_its_own_side`).

---

### Task 1: Migration 013

**Files:**
- Create: `catalogue/db/migrations/013_disc_merge.sql`
- Test: `tests/integration/catalogue/test_migrations.py`

**Interfaces:**
- Produces: column `source_record.own_disc_id bigint null references disc(id)`.

- [ ] **Step 1: Write the failing test** `test_013_adds_own_disc_id` in `test_migrations.py`: after migrating, `information_schema.columns` has `("source_record", "own_disc_id")` with `is_nullable = 'YES'`, and inserting `own_disc_id = <nonexistent id>` raises `psycopg.errors.ForeignKeyViolation`.
- [ ] **Step 2: Run it, expect FAIL** — `docker compose run --rm test pytest tests/integration/catalogue/test_migrations.py -k 013 -v`
- [ ] **Step 3: Write the migration** with a header comment in the style of `011_disc_candidates.sql` (spec path, "Schema only", meaning of null).
- [ ] **Step 4: Run it, expect PASS.**
- [ ] **Step 5: Commit** `Add own_disc_id for reversible disc merges`.

### Task 2: Side links from the payloads

**Files:**
- Create: `catalogue/disc_merge.py` (module docstring: purpose, usage line, spec path)
- Test: `tests/integration/catalogue/test_disc_merge_links.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class Side: record_id: int; source: str; own_disc: int; disc: int; label_ids: frozenset[int]; order_no: str | None; external_id: str`
  - `load_sides(conn, limit: int | None = None) -> dict[int, Side]` — all DNB and SLUB records (withdrawn included). `own_disc = coalesce(own_disc_id, disc_id)`. `label_ids`: registered `record_issue.label_id` of kind `disc`. `order_no`: SLUB `view` entry ending in ` (Bestellnummer)`, suffix stripped, trimmed (first one); None for DNB. `limit`: only the first `limit` records by id.
  - `load_links(conn, sides: dict[int, Side]) -> tuple[set[tuple[int, int]], int]` — undirected pairs `(a, b)` with `a < b`, both in `sides`, plus the count of DNB links whose target external ID is not a DNB record (`missing_target`).

- [ ] **Step 1: Write the failing tests** (payloads inline, records inserted like `record()` in `test_disc_candidates_job.py`):
  - `test_dnb_777_links_both_ways`: DNB `d1` payload `{"df": [["777","0","8",[["i","Erscheint mit"],["w","(DE-101)d2"]]]]}`, `d2` without 777 → links `{(id_d1, id_d2)}`.
  - `test_dnb_link_to_missing_record_is_counted`: `d1` → `(DE-101)nope` → no link, missing count 1.
  - `test_dnb_self_link_is_ignored`.
  - `test_slub_shared_shelfmark_links`: `s1` view `["Fon-SNP-A 1527 & Fon-SNP-A 7911", "85063 (Bestellnummer)"]`, `s2` view `["Fon-SNP-A 7911"]`, `s3` view `["Fon-SNP-A 9999"]` → links `{(s1, s2)}`; `sides[s1].order_no == "85063"`.
  - `test_slub_range_shelfmark_is_one_value`: two records with `"Fon-SNP-A 246 - Fon-SNP-A 261"` link; a record with `"Fon-SNP-A 246"` does not.
  - `test_withdrawn_records_are_linked`: withdrawn `d2` still in `sides` and linked.
  - `test_limit_loads_first_records_only`.
- [ ] **Step 2: Run, expect FAIL** — `docker compose run --rm test pytest tests/integration/catalogue/test_disc_merge_links.py -v`
- [ ] **Step 3: Implement** `Side`, `load_sides`, `load_links`. Extract links in SQL (jsonb, as in the spec's findings: 777 `$w` matched with `'\(DE-101\)(.*)'`; SLUB `view` entries starting `Fon-SNP-`, split on ` & `, trimmed) and join on `(source_id, external_id)` / equal shelfmark; pairs in Python.
- [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Commit** `Read side links of DNB and SLUB records`.

### Task 3: Groups and survivors (pure)

**Files:**
- Modify: `catalogue/disc_merge.py`
- Test: `tests/unit/catalogue/test_disc_merge.py`

**Interfaces:**
- Consumes: `Side` (Task 2).
- Produces:
  - `@dataclass(frozen=True) class Grouping: merged: list[tuple[int, ...]]; unmerged: dict[str, list[tuple[int, ...]]]` — reasons `"size"`, `"cross_label"`, `"decision"`.
  - `group_sides(sides: Mapping[int, Side], links: Iterable[tuple[int, int]], rejected: set[frozenset[int]], confirmed: set[frozenset[int]]) -> Grouping`
  - `assign_discs(sides: Mapping[int, Side], merged: Iterable[tuple[int, ...]]) -> dict[int, int]` — desired `disc_id` per record id (every record in `sides`).

Group rules (in this order): connected components over `links ∪ confirmed` (confirmed only if both records are in `sides` and of the same source); a component containing both records of a `rejected` pair → `decision`; DNB component of size > 2 → `size`; SLUB component of size > 2 → split by equal `order_no`, each part of exactly two is checked further, the rest → `size`; a pair whose two records both have non-empty `label_ids` with empty intersection → `cross_label` (a `confirmed` decision does not override this); singletons are neither merged nor reported.

Survivor per merged group (spec "Survivor stability"):

```python
owns = {sides[r].own_disc for r in group}
kept = {sides[r].disc for r in group} & owns
survivor = min(kept) if kept else min(owns)
```

Records not in a merged group get `own_disc`.

- [ ] **Step 1: Write the failing tests:**
  - `test_pair_merges_to_lowest_own_disc`: own discs 20, 10 → both 10.
  - `test_existing_merge_keeps_its_survivor`: own discs 10 and 20, both currently on 20 → both stay on 20 (not moved to 10).
  - `test_group_of_three_dnb_is_not_merged` → `unmerged["size"]`.
  - `test_slub_album_split_by_order_number`: four records linked by one shelfmark, order numbers `7625, 7625, 7626, 7626` → two merged pairs.
  - `test_slub_album_leftover_is_reported`: order numbers `7625, 7625, 7626` → one pair merged, one record in `unmerged["size"]`.
  - `test_cross_label_pair_stays_apart`: label_ids `{1}` / `{2}` → `cross_label`; `{1}` / `{}` merges.
  - `test_rejected_pair_stays_apart` and `test_confirmed_same_source_pair_merges_without_link`.
  - `test_owner_leaving_moves_survivor`: group `{a (own 10), b (own 20)}` both on 10; new grouping merges only `b` with `c (own 30)` → b, c on 20; a on 10.
- [ ] **Step 2: Run, expect FAIL** — `docker compose run --rm test pytest tests/unit/catalogue/test_disc_merge.py -v`
- [ ] **Step 3: Implement** `Grouping`, `group_sides`, `assign_discs` (union-find; deterministic order: groups sorted by min record id).
- [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Commit** `Group side records into discs with stable survivors`.

### Task 4: Job `merge-discs` (write, redirects, report, wiring, docs)

**Files:**
- Modify: `catalogue/disc_merge.py`, `catalogue/jobs.py` (docstring line, `_merge_discs`, parser with `--dry-run`, `--limit`), `catalogue/disc_candidates.py` (`_apply_decisions`: only pairs with `ra.source_id <> rb.source_id`, so same-source decisions never enter `disc_candidate`), `docs/operations.md` (section "One-time rollout: disc merge v1" and the list of steps to repeat after imports), `README.md` (job list, if it lists jobs)
- Test: `tests/integration/catalogue/test_disc_merge_job.py`, `tests/integration/catalogue/test_jobs.py`, `tests/integration/catalogue/test_disc_candidates_job.py`

**Interfaces:**
- Consumes: Tasks 2–3.
- Produces:
  - `load_decisions(conn) -> tuple[set[frozenset[int]], set[frozenset[int]]]` — (rejected, confirmed) record-id pairs from `disc_match_decision` where both sides are of the same source.
  - `build(conn, dry_run: bool = False, limit: int | None = None, batch_size: int = 10_000) -> dict` — counts: `records_moved`, `records_returned`, `merged_groups` per source, `unmerged` per reason, `missing_target`, `redirects_set`, `redirects_deleted`.
  - `sync_redirects(conn) -> tuple[int, int]` — (set, deleted).
  - `report(conn, counts: dict, grouping: Grouping, sides: dict[int, Side], examples: int = 20) -> str` — markdown.
  - `main(argv: list[str] | None = None) -> None` — `--dry-run`, `--limit N`, `--batch-size N`; holds `pipeline_lock` also in dry run; prints the report.

`build` order: load sides, links, decisions → `group_sides` → `assign_discs` → for records whose desired disc differs from `disc`: `update source_record set disc_id = %s, own_disc_id = (null if desired == own_disc else own_disc)` in batches with `Progress("merge-discs", n)` → `sync_redirects` → `refresh_figures` (only if something moved). Dry run: same computation, no writes, counts as if written. `sync_redirects`: for every record, own disc `o = coalesce(own_disc_id, disc_id)`; if `o` is no record's `disc_id`, upsert `disc_redirect(o → disc_id of the record owning o)`; delete rows whose `old_id` is some record's `disc_id`.

Report sections: counts table; merged discs per source; unmerged by reason with up to `examples` rows each; random sample of merged discs (seeded, deterministic) with external ID, label / number, title, matrix, shelfmark (SLUB).

- [ ] **Step 1: Write the failing tests** (fixtures built with `add_statement` from `tests/catalogue_web_data.py` plus a payload update, or own helper; reference cases as data):
  - `test_dnb_side_pair_becomes_one_disc`: Decca F 2052, `381245691` (Pt. 1, GB 2162) ↔ `381245705` (Pt. 2, GB 2163) → same `disc_id` = lower own disc; `disc_redirect` has the other → survivor; `own_disc_id` set only on the moved record.
  - `test_battistini_sides`: SLUB 7233/8017 (shelfmarks `Fon-SNP-A 1527 & Fon-SNP-A 7911`, 052305/052306) → one disc; 9755/9809 (`Fon-SNP-A 6472`) → one disc; 1409 (`Fon-SNP-A 6961`), 2609 (`Fon-SNP-A 19632`) unchanged.
  - `test_gigli_couplings_stay_separate`: 11366 + 685 (`Fon-SNP-A 1556 & …`) → one disc; 12216 + 12824 (`Fon-SNP-A 17063 & Fon-SNP-A 21947`) → another; the two discs differ.
  - `test_second_run_writes_nothing`: second `build` returns `records_moved == 0`, `redirects_set == 0`.
  - `test_rejected_decision_undoes_merge`: after merge, `record_disc_decision(conn, a, b, "rejected", "test")`, rerun → both on own discs, `own_disc_id` null, no redirect rows for them, no `disc_candidate` row for the pair.
  - `test_withdrawn_side_keeps_pair_merged`: withdraw the survivor's record, rerun → public side still on survivor disc, redirects unchanged.
  - `test_dry_run_writes_nothing`: counts > 0, table state unchanged.
  - `test_report_lists_unmerged_reasons`: report contains "size", "cross_label".
  - `test_jobs_merge_discs_command` in `test_jobs.py`: parser accepts `merge-discs --dry-run --limit 5`.
  - `test_same_source_decision_not_in_candidates` in `test_disc_candidates_job.py`.
- [ ] **Step 2: Run, expect FAIL** — `docker compose run --rm test pytest tests/integration/catalogue/test_disc_merge_job.py tests/integration/catalogue/test_jobs.py tests/integration/catalogue/test_disc_candidates_job.py -v`
- [ ] **Step 3: Implement** `load_decisions`, `build`, `sync_redirects`, `report`, `main`, the jobs wiring and the `_apply_decisions` filter.
- [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Write the docs**: `docs/operations.md` rollout (deploy runs migration 013 → `merge-discs --dry-run` → owner review → `merge-discs`; rerun after imports, `catalog-keys`, re-derives); how to undo a merge (`record_disc_decision(..., "rejected", ...)` then rerun).
- [ ] **Step 6: Commit** `Add the merge-discs job`.

### Task 5: Pages for merged discs

**Files:**
- Modify: `catalogue/web/model.py` (`DiscPage.title`), `catalogue/web/sides.py` (`SideBlock.listen`), `catalogue/web/queries/search.py` (`disc_rows` title), `catalogue/web/queries/discs.py` (new helper), `catalogue/web/templates/disc.html` (side row listen, kicker numbers)
- Test: `tests/integration/catalogue/web/test_web_disc_page.py`, `tests/integration/catalogue/web/test_web_search.py`, `tests/integration/catalogue/web/test_web_person_page.py`, `tests/e2e/catalogue/test_web_browser.py`

**Interfaces:**
- Produces:
  - `PER_SIDE_SOURCES = frozenset({"dnb", "slub"})` in `catalogue/web/model.py`.
  - `DiscPage.title`: if the statements hold more than one record of one per-side source, the distinct record titles (`record_title or title`, first statement per record) of those records joined with `" / "`, records ordered by (catalog_no, matrix_raw, external_id) of their first statement; else as today.
  - `joined_titles(conn, disc_ids: list[int]) -> dict[int, str]` in `catalogue/web/queries/discs.py`: the same rule in SQL over public records, only for discs where it applies; `disc_rows` uses it before the anchor title.
  - `SideBlock.listen: tuple[str, str | None] | None` — first copy with a `listen_url` among the block's statements (unrestricted first).
  - Template: each side row shows `s.listen` instead of `page.listen`; the kicker shows the anchor label and all distinct catalogue numbers joined with `" / "`, and the "Cat. no." part of the years line is dropped when the kicker shows them.

- [ ] **Step 1: Write the failing tests:**
  - `test_merged_dnb_disc_title_joins_sides`: two DNB records "Romanze, I. Teil" (E 9563, 04983) and "Romanze, II. Teil" (E 9563, 04897) on one disc → `<h1>` is "Romanze, I. Teil / Romanze, II. Teil"; both side titles in `h-sides`.
  - `test_discogs_disc_title_unchanged`: the existing `_two_sides` Discogs disc keeps its single title.
  - `test_listen_link_only_on_its_own_side`: SLUB record A with a copy having `listen_url`, record B without, same disc → exactly one Listen link inside `h-sides`, in A's row.
  - `test_kicker_shows_both_side_numbers`: Odeon Rxx 76591 / Rxx 76592 on one disc → kicker text contains "Rxx 76591 / Rxx 76592".
  - `test_search_row_uses_joined_title` (`test_web_search.py`) and `test_person_row_uses_joined_title` (`test_web_person_page.py`).
  - e2e `test_merged_disc_shows_both_sides` in `test_web_browser.py`: open the merged disc, both side titles visible, old disc URL lands on it.
- [ ] **Step 2: Run, expect FAIL** — `docker compose run --rm test pytest tests/integration/catalogue/web -k "joined or merged or listen_link_only or both_side" -v`
- [ ] **Step 3: Implement** the model, sides, query and template changes. Merge records onto one disc in tests by `update source_record set disc_id = …` (the job is not needed for page tests).
- [ ] **Step 4: Run, expect PASS**, then the full web and e2e folders: `docker compose run --rm test pytest tests/integration/catalogue/web tests/e2e -v`.
- [ ] **Step 5: Commit** `Show merged discs with joined titles and per-side listen links`.

### Task 6: Runtime estimate and dry-run numbers (local, read-only)

**Files:**
- Create: `docs/catalogue-disc-merge-report.md`

- [ ] **Step 1:** Check `pg_stat_activity` on the local `catalogue` DB for other long queries; if any, stop and ask the owner.
- [ ] **Step 2:** `docker compose exec catalogue python -m catalogue.disc_merge --dry-run --limit 10000` (migration 013 applied first via `python -m catalogue.jobs migrate`, which is schema only). Record wall time.
- [ ] **Step 3:** Extrapolate to all ~342,000 DNB + SLUB records; note the expected write count from the full dry run's counts (`docker compose exec catalogue python -m catalogue.disc_merge --dry-run`, read-only, only if the sample shows it stays under 15 minutes; otherwise ask the owner first).
- [ ] **Step 4:** Save the dry-run report and timings to `docs/catalogue-disc-merge-report.md`, with the reference cases checked against the spec's expected results.
- [ ] **Step 5: Commit** `Add disc merge dry-run report`.

The real full run (local or staging) happens only after the owner reviewed the report.
