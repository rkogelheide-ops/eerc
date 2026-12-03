# Label and catalogue-number normalisation (step 3) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every source record carries normalised label + catalogue-number keys, records of different sources with equal keys become scored disc candidates, and search matches catalogue numbers by these keys.

**Architecture:** A label registry lives in `catalogue/data/labels.csv` (stable IDs, reviewed by PR) and is mirrored into `label` / `label_alias` before every run that writes keys. `catalogue/labels.py` resolves a raw label to a scope; `catalogue/catalog.py` turns label scope + raw number into `CatalogKey`s, built like `catalogue/matrix.py`. Importers gain an `issues(payload)` contract function; the import flow and a resumable job `catalog-keys` write `record_issue` rows. A job `disc-candidates` pairs records of different sources with equal keys and scores them with matrix, title, person and year evidence. Merging discs is not part of this plan (disc-merge design, later).

**Tech Stack:** Python 3.12, psycopg 3, PostgreSQL, Flask, pytest + Playwright, Docker Compose.

**Spec:** `docs/superpowers/specs/2026-12-02-label-catalog-normalization-design.md` (with the owner's decisions of 2026-12-03). Context: `docs/superpowers/specs/2026-12-02-disc-level-design.md`.

## Global Constraints

- Branch `feature/eerc-catalog-keys` from `main` **after PR #28 is merged** (needs migration 009 and `source_record.disc_id`). Task 1 is read-only and may start earlier.
- English code, comments, commit messages and docs. No new UI strings are planned; if one appears, it needs English and German (`messages.po`, compiled `.mo`).
- **A different label is a different disc**, even with identical matrices. Shared matrices are evidence only, never a merge reason on their own (spec, Decisions 1).
- **A number without a label never matches.** Placeholder labels (`ZZ [Label unbekannt]`, empty) and placeholder numbers (`none`, `o. Nr.`, `-`, `[ohne Nummer]`) produce no key.
- Sub-labels have their own `label` row with `parent_label_id`; parent/child pairs are `candidate` at most (Decisions 2).
- Label list = repo file `catalogue/data/labels.csv`, mirrored into the DB by code (Decisions 3). Label IDs are written in the file, never reused or renumbered (Decisions 4: later `/label/<id>`).
- Leading zeros, suffix letters and qualifiers are never dropped without a family rule backed by evidence; the raw value stays in the row.
- Every rule and every alias batch is measured against the ground-truth set (Task 1) before it is adopted; the measured numbers go into a comment next to the rule, as in `matrix.py` ("titles agree x % (baseline y %)").
- `mention.label` and `mention.catalog_no` stay unchanged. `catalogue/matrix.py` behaviour stays unchanged (no matrix `NORMALIZER_VERSION` bump in this plan).
- Migrations change the schema only; data is written by jobs (AGENTS.md).
- Tests: in the worktree run `docker compose -p eerc-catalog-keys run --rm test` (single file: `... run --rm test pytest <path> -v`). Below, `docker compose run --rm test` stands for this.
- The local `catalogue` database is shared and holds the full import: ask the owner before running anything against it (Tasks 1, 3, 5, 7, 8), and only when no import job runs. Never `docker compose down -v` or anything removing `eerc_db-data`.
- No Azure workflow run without the owner's OK.

## Deviations from the spec (for the owner)

1. **`matrix_family()` stays word-based for now.** The spec wants it to look up the registry. That would change matrix keys and need a matrix re-normalisation. Here a test makes registry families and `matrix_family()` agree; switching the lookup is a later change with a `NORMALIZER_VERSION` bump.
2. **`LABEL_ALIASES` stays in `search_input.py`** for the `/matrix/<label>/...` slugs. Search recognises labels through the registry in addition (Task 9).
3. **Without a recognised label, search matches the number part of the key across all labels** (`catalog_body`, see Task 6) instead of "normalising under each family". It gives the same effect with one indexed lookup. It is only a search hit, never a disc match.
4. **Disc-match decisions are keyed by both records' `(source, external_id)`.** The raw label/number values are stored with them for display, not as part of the key. A record pair is one decision, whatever the raw values say.

## Review Focus

1. **Same number, different label** (BnF `RCA Victor M 1044` vs DNB `Aeolian-Vocalion M-1044`; `Typic 1099` vs about 50 labels): no candidate pair. Pinned in Task 8.
2. **Placeholder label or number** (`ZZ [Label unbekannt] (LC 0758)`, Discogs `none`): no key, no pair, and the search does not jump to such discs. Pinned in Tasks 2, 4 and 8.
3. **Equal key, both records have matrices, none shared** (country issue / reissue): never `confirmed`. Pinned in Task 8.
4. **Re-import with a changed payload, and withdrawn records:** issue rows are replaced and not duplicated. Withdrawn records produce no candidates. Pinned in Tasks 6 and 8.
5. **Search for a number with an unknown label** ("Typic 1099"): shows a list, never a jump to one disc picked at random. Pinned in Task 9.

---

### Task 1: Phase 0 evidence tool and report

**Files:**
- Create: `catalogue/catalog_evidence.py`
- Create: `docs/catalogue-label-catalog-evidence.md` (generated report, then annotated)
- Test: `tests/integration/catalogue/test_catalog_evidence.py`, `tests/unit/catalogue/test_catalog_evidence.py`

**Interfaces:**
- Produces:
  - `GroundTruthPair` (frozen dataclass): `record_a, record_b: int`, `source_a, source_b: str`, `label_a, label_b, catalog_a, catalog_b, title_a, title_b: str | None`, `relation: str` (`"equal"` = same non-empty recording set, `"subset"` = one record's recordings within the other's, the DNB per-side case).
  - `ground_truth_pairs(conn, max_group: int = 50) -> list[GroundTruthPair]`: pairs of public records from **different sources** sharing recordings. Recording groups with more than `max_group` records are skipped and counted.
  - `measure(pairs, key_fn: Callable[[str | None, str | None], set[str]]) -> Measure` with `same: int`, `different: int`, `no_key: int` and `examples: dict[str, list[GroundTruthPair]]` (up to 10 per bucket). `key_fn(label, catalog_no)` returns the keys of one side; "same" means the key sets intersect.
  - `crude_key(label, catalog_no) -> set[str]`: the baseline, i.e. letters+digits of the label and of the number (today's `normalise_catalog` plus the label).
  - `label_inventory(conn) -> list[LabelSpelling]` (`source`, `raw`, `mentions`, `cumulative_share`) and `catalog_shapes(conn, top: int = 40) -> list[ShapeCount]` (`family`, `shape`, `count`, `examples`). The shape maps digits to `9` and letters to `A` and keeps every other character.
  - `over_merges(conn, key_sql: str) -> list[dict]`: records of different sources with an equal key (as a SQL expression over `m.label`, `m.catalog_no`) whose recordings are both non-empty and disjoint, with an example row per key.
  - CLI `python -m catalogue.catalog_evidence report --out <path>`: read-only, sets `statement_timeout`, takes no pipeline lock, writes Markdown with real rows per case.

- [ ] **Step 1: Write failing tests.** Unit tests: `crude_key("Odéon", "O-2181") == {"odeon|o2181"}`, `crude_key(None, "1") == set()`, and `measure` counts same/different/no_key on three hand-made pairs. Integration test `test_ground_truth_pairs_on_fixtures`: import the Discogs and DNB fixtures, link one recording by hand-inserted mentions sharing a matrix, and assert one `"equal"` pair across sources with no pair inside one source.
- [ ] **Step 2: Run, expect FAIL.** `docker compose run --rm test pytest tests/unit/catalogue/test_catalog_evidence.py tests/integration/catalogue/test_catalog_evidence.py -v`
- [ ] **Step 3: Implement `catalogue/catalog_evidence.py`.** Use a temp table of record → sorted `array_agg(distinct recording_id)` over public mentions, then a self-join on recording within the group size cap.
- [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Commit.** `git commit -m "Add evidence tool for label and catalogue-number normalisation"`
- [ ] **Step 6: Run the report on the local full DB (owner's OK first, no import job running).** `docker compose run --rm app python -m catalogue.catalog_evidence report --out docs/catalogue-label-catalog-evidence.md`. Expected: label inventory per source down to 90 % cumulative share, shape tables per family, ground-truth counts (`equal` / `subset` per source pair), the baseline `measure(pairs, crude_key)` and the over-merges of the crude key, with runtimes.
- [ ] **Step 7: Owner checkpoint.** Show the report with real rows per case: DNB qualifier pairs (`19714 (2m)` vs `19714`), the Gramophone `G.C.-3-…` shapes, leading-zero pairs and the over-merge examples. Record the owner's remarks at the end of the report and commit it.

---

### Task 2: Label cleaning and registry loader

**Files:**
- Create: `catalogue/labels.py`, `catalogue/data/labels.csv` (header and a seed of the matrix family labels only)
- Test: `tests/unit/catalogue/test_labels.py`

**Interfaces:**
- Produces:
  - `clean_label(raw: str | None) -> CleanLabel` with `name: str` (NFC, casefold, accents removed, whitespace collapsed, quotes removed, generic words `record`, `records`, `records inc.`, `disque`, `schallplatte`, `platte` dropped at the start or end), `dnb_code: str | None` (`"LC 0015"`), `placeholder: bool`.
  - `Label` (frozen): `id: int`, `name: str`, `family: str | None`, `parent_id: int | None`, `dnb_label_code: str | None`, `discogs_ids: tuple[int, ...]`, `wikidata: str | None`, `aliases: tuple[str, ...]`.
  - `Registry`: `labels: dict[int, Label]`, `digest: str` (sha256 of the CSV bytes), `resolve(raw: str | None, discogs_id: int | None = None) -> LabelMatch`.
  - `LabelMatch` (frozen): `label_id: int | None`, `family: str | None`, `parent_id: int | None`, `scope: str | None`. Scope is `"label:<id>"`, or `"generic:<cleaned name>"` when unresolved, or `None` for a placeholder.
  - `load_registry(path: Path = LABELS_CSV) -> Registry` and `default_registry() -> Registry` (cached).
  - CSV columns: `id,name,family,parent_id,dnb_label_code,discogs_ids,wikidata,aliases`. `discogs_ids` and `aliases` are `|`-separated, and aliases are stored already cleaned.
  - Lookup order in `resolve`: Discogs ID → DNB code → alias → cleaned canonical name.

- [ ] **Step 1: Write failing tests.**
  - `clean_label("Odeon (LC 0015)")` → name `odeon`, dnb_code `LC 0015`.
  - `clean_label("Apollo (23)").name == "apollo"`.
  - `clean_label('Schallplatte "Grammophon"').name == "grammophon"`.
  - `clean_label("Disque Pathé").name == "pathe"`.
  - `clean_label("ZZ [Label unbekannt] (LC 0758)").placeholder` and `clean_label("").placeholder`.
  - `resolve("DECCA") == resolve("Decca")`, both with a `label:` scope.
  - `resolve("Typic").scope == "generic:typic"`.
  - `resolve("ZZ [Label unbekannt] (LC 0758)").scope is None`.
  - A Discogs ID wins over a differing spelling.
  - `test_registry_file_is_valid`: IDs unique and positive, every `parent_id` exists, no alias on two labels, every family in `matrix.KNOWN_FAMILIES` or empty.
  - `test_registry_family_agrees_with_matrix_family`: for every label with a family, `matrix_family(name)` equals it (deviation 1).
- [ ] **Step 2: Run, expect FAIL.** `docker compose run --rm test pytest tests/unit/catalogue/test_labels.py -v`
- [ ] **Step 3: Implement `catalogue/labels.py` and seed `labels.csv`** with one row per matrix family label (`Fonotipia`, `Pathé`, `Odeon`, `Parlophon`, `Beka`, `Columbia`, `Gramophone`, `His Master's Voice`, `Electrola`, `Zonophon`, `Decca`, `Grammophon`, `Polydor`). No external IDs yet.
- [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Commit.** `git commit -m "Add label registry and label cleaning"`

---

### Task 3: Label registry v1 from the inventory (owner review)

**Files:**
- Modify: `catalogue/labels.py` (add `propose`), `catalogue/data/labels.csv`
- Test: `tests/integration/catalogue/test_label_propose.py`

**Interfaces:**
- Consumes: `label_inventory`, `ground_truth_pairs`, `measure` (Task 1); `clean_label`, `load_registry` (Task 2).
- Produces: `propose(conn, registry) -> list[Proposal]`, where `Proposal` has `cleaned`, `raw_examples`, `mentions_by_source`, `dnb_codes`, `discogs_ids`, `suggested_label_id: int | None`, `reason` (`"dnb_code"`, `"discogs_id"`, `"ground_truth"`, `"name"`). CLI `python -m catalogue.labels propose --out <csv>` writes the proposals for review. It does not write `labels.csv`.

- [ ] **Step 1: Write a failing integration test.** On the fixtures, `propose` groups two spellings that share a Discogs ID into one proposal, and suggests an existing label when the cleaned name equals an alias.
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement `propose`.** Take the spellings covering 90 % of mentions per source. Group them by DNB code, then Discogs ID, then ground-truth pairs whose cleaned labels differ (suggested as alias), then cleaned name.
- [ ] **Step 4: Run, expect PASS. Commit.** `git commit -m "Propose label registry entries from the inventory"`
- [ ] **Step 5: Run `propose` on the local full DB** (owner's OK) into the scratchpad, not the repo.
- [ ] **Step 6: Owner checkpoint.** Present the proposals as cases with real rows: sub-labels (`Victor Red Seal`, `RCA Victor Red Seal` → own row with parent), groups that join different-looking names, and every ground-truth alias, because a different label is a different disc and only the owner merges spellings. Write the accepted rows into `labels.csv`.
- [ ] **Step 7: Measure.** Count ground-truth pairs with cleaned spellings that look alike but have different `label_id` (missing aliases) before and after. Write the coverage per source (share of mentions with a `label:` scope) into the evidence report.
- [ ] **Step 8: Commit.** `git commit -m "Add label registry v1"`

---

### Task 4: Catalogue-number normaliser, general rules

**Files:**
- Create: `catalogue/catalog.py`
- Test: `tests/unit/catalogue/test_catalog.py`

**Interfaces:**
- Consumes: `LabelMatch`, `Registry.digest` (Task 2).
- Produces:
  - `CATALOG_RULES_VERSION = "1"`; `catalog_normalizer_version(registry) -> str` = `f"{CATALOG_RULES_VERSION}.{registry.digest[:8]}"`, so every label list change counts as a new version.
  - `CatalogKey` (frozen): `scope: str`, `family: str | None`, `raw: str`, `series: str = ""`, `number: str = ""`, `suffix: str = ""`, `qualifier: str = ""`, `kind: str = "disc"` (`"disc"` or `"side"`), `uncertain: bool = False`. Properties: `body` = `f"{series}|{number}|{suffix}"` (or `f"raw:{cleaned raw}"` without a number) and `key` = `f"{scope}|{body}"`.
  - `normalize_catalog(label: LabelMatch, raw: str | None) -> list[CatalogKey]`. Returns `[]` when `label.scope is None` or the raw value is empty or a placeholder.
- Reuse from `matrix.py`: `THOUSANDS_DOT`, NFC, `_` as separator, bracket handling (round = wrapping, square = parsed and uncertain).

- [ ] **Step 1: Write failing tests** with `L = LabelMatch(7, None, None, "label:7")`, asserting `(series, number, suffix, qualifier, kind, uncertain)`:
  - `E. G. 1133`, `EG 1133` → equal key `label:7|EG|1133|`. `E.G.1169` → `EG`, `1169`.
  - `D.B.2409` → `DB`, `2409`. `Sp.B 41807` → `SPB`, `41807`.
  - `170.076` → `170076`. `48 687` → `48687`. `X. 2.620` → `X`, `2620`.
  - `O-31412`, `O 11998`, `O - 7234` → series `O`.
  - `111495/111496` → two keys of kind `side`. `1234/56` → one raw key, uncertain.
  - `19714 (2m)` → number `19714`, qualifier `2m`. `T 40576 (2)` → `T`, `40576`, qualifier `2`.
  - `052308` → number `052308`, and its key ≠ the key of `52308`.
  - `14042-F` → suffix `F`. `8789 V` (Discogs fixture) → suffix `V`.
  - `G.C.-3-12140`, `GC-2-42676 x`, `2-042065` → raw fallback, uncertain (until Task 5).
  - `[1234]` → parsed, uncertain.
  - `none`, `o. Nr.`, `-`, `[ohne Nummer]`, `""`, `None` → `[]`.
  - Placeholder label (`scope None`) with `1234` → `[]`.
  - `generic:typic` scope with `1099` → key `generic:typic||1099|`, not uncertain.
  - `catalog_normalizer_version` changes when the registry digest changes.
- [ ] **Step 2: Run, expect FAIL.** `docker compose run --rm test pytest tests/unit/catalogue/test_catalog.py -v`
- [ ] **Step 3: Implement `catalogue/catalog.py`.** A header comment explains the rules as in `matrix.py`. General pattern after cleaning: optional letter series (dots, spaces and hyphens inside and after it dropped, upper-cased), digits, optional single trailing letter after a hyphen or space. Anything else becomes the raw fallback.
- [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Measure** with `measure(pairs, key_fn)`, where `key_fn` resolves the label with `default_registry()` and returns `{k.key for k in normalize_catalog(...)}`. Also run `over_merges` with the same keys (computed in Python over the ground-truth records). Owner's OK first. Put the numbers next to the baseline in the evidence report.
- [ ] **Step 6: Commit.** `git commit -m "Add catalogue-number normaliser with general rules"`

---

### Task 5: Family rules that pass the evidence check (owner checkpoint)

**Files:**
- Modify: `catalogue/catalog.py`, `tests/unit/catalogue/test_catalog.py`, `docs/catalogue-label-catalog-evidence.md`

**Interfaces:**
- Consumes: `measure`, `over_merges` (Task 1); `normalize_catalog` (Task 4).
- Produces: no new names. Each adopted rule raises `CATALOG_RULES_VERSION` by one.

Hypotheses from the spec, each checked on its own: Gramophone `G.C.-`/`GC` prefix is label text and the digit before the hyphen belongs to the number; series shared across HMV/Gramophone/Electrola (only measured, since different labels never match, see Decisions 1); Lindström `O`/`A` series letter; US Columbia `-D`/`-F` suffix is part of the number; Polydor/Grammophon space-thousands; DNB qualifiers (do records that differ only in the qualifier agree in title?).

- [ ] **Step 1: For each hypothesis, measure** on the local DB (owner's OK). Count the keys it merges and how often their titles agree, against the baseline title agreement of the family. A rule is adopted only if the merged keys agree at least as often as the baseline and the over-merge count does not rise.
- [ ] **Step 2: Owner checkpoint.** Per hypothesis, show the numbers and 5 real row pairs it would merge. Adopt only the rules the owner accepts.
- [ ] **Step 3: Per adopted rule, write a failing test** with the real values (for example `G.C.-3-12140` and `3-12140` under a Gramophone label give equal keys). Run it, expect FAIL.
- [ ] **Step 4: Implement the rule** with a comment that holds the measured numbers and the date. Raise `CATALOG_RULES_VERSION`. Run, expect PASS.
- [ ] **Step 5: Commit** (one commit per rule). `git commit -m "Catalogue numbers: <rule>"`

---

### Task 6: Storage, label mirror and importer contract

**Files:**
- Create: `catalogue/db/migrations/010_catalog_keys.sql`
- Modify: `catalogue/labels.py` (add `sync_labels`), `catalogue/importers/model.py`, `catalogue/importers/flow.py`, `catalogue/importers/discogs.py`, `dnb.py`, `bnf.py`, `slub.py`
- Test: `tests/integration/catalogue/test_migrations.py`, `tests/integration/catalogue/test_import_flow.py`, the four importer unit tests, `tests/integration/catalogue/test_label_sync.py`

**Interfaces:**
- Consumes: `Registry`, `default_registry`, `LabelMatch` (Task 2); `normalize_catalog`, `catalog_normalizer_version` (Task 4).
- Produces:
  - Tables `label`, `label_alias` and `record_issue` as in the spec ("Data model"), plus:
    - `record_issue.catalog_body text` with index `record_issue_body`;
    - `record_issue.parent_label_id bigint`;
    - `record_issue.catalog_key` nullable; a row without a key still records the raw values;
    - `source_record.issues_version text`.
  - `label.id` comes from the CSV, so the column is `bigint primary key`, not `bigserial`.
  - `sync_labels(conn, registry) -> int`: upserts every label by id, replaces `label_alias`, never deletes a `label` row (stable IDs), and returns the number of changed rows.
  - `IssueData` in `model.py`: `label_raw: str | None`, `catalog_raw: str | None`, `kind: str = "disc"`, `discogs_label_id: int | None = None`.
  - Optional contract function `issues(payload) -> list[IssueData]`.
  - `flow.issues_of(importer, payload) -> list[IssueData]`: uses `importer.issues` if it exists. Otherwise it returns the de-duplicated `(label, catalog_no)` pairs of `importer.derive(payload)`.
  - `flow.write_issues(conn, registry, rows: list[tuple[int, list[IssueData]]]) -> None`: deletes and re-inserts the rows of these records and sets `issues_version`.
- Source mapping (spec, "Import"):
  - Discogs: every `payload["labels"]` entry (`name`, `catno`, `id` as int).
  - BnF: every `071` ind1=0 (`$b` label, `$a` number).
  - DNB: every `028` ind1=3 (`$b`, `$a`).
  - SLUB: the `(Label)` and `(Katalognummer)` view values, paired by position. A number without a label stays without a key.

- [ ] **Step 1: Write failing tests.**
  - Migration: the tables, columns and indexes exist.
  - `sync_labels` twice: the second call returns 0, and a removed alias disappears.
  - Discogs `issues` for a release with two labels gives two `IssueData` with IDs.
  - DNB/BnF/SLUB `issues` on one fixture each give the expected raw pairs.
  - Import flow: after `run_import`, each record has `record_issue` rows with `issues_version` set.
  - A re-import with a changed payload replaces the rows (same count, new values, no duplicates).
  - A placeholder label gives a row with `catalog_key is null`.
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement.** Write `010_catalog_keys.sql` (schema only). `run_import` calls `sync_labels(conn, default_registry())` once at the start, so the `label_id` foreign keys always resolve. `_import_batch` calls `write_issues` for `to_derive` in the batch's transaction.
- [ ] **Step 4: Run, expect PASS**, plus the whole suite: `docker compose run --rm test`.
- [ ] **Step 5: Commit.** `git commit -m "Store label and catalogue-number keys per record"`

---

### Task 7: Job `catalog-keys` (backfill and re-normalise)

**Files:**
- Create: `catalogue/catalog_keys.py`
- Modify: `catalogue/jobs.py`, `.github/workflows/catalogue-job.yml` (command option and header comment), `README.md`, `docs/operations.md`
- Test: `tests/integration/catalogue/test_catalog_keys_job.py`, `tests/integration/catalogue/test_jobs.py`

**Interfaces:**
- Consumes: `sync_labels`, `issues_of`, `write_issues` (Task 6).
- Produces: `refresh(conn, batch_size: int = 5_000, limit: int | None = None) -> int`. It works in id-range batches as `discs.backfill` does and handles records with `issues_version is distinct from catalog_normalizer_version(registry)`, one commit per batch. It takes each record's importer from its source code and returns the number of records written. `main(argv)` holds the pipeline lock. The job command is `catalog-keys`.

- [ ] **Step 1: Write failing tests.**
  - After clearing `record_issue` and `issues_version`, `refresh` restores exactly what the import wrote.
  - A second run returns 0.
  - A changed registry digest makes every record stale again.
  - `--limit` stops early.
  - `python -m catalogue.jobs catalog-keys` is accepted by the parser.
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement.** Add the job, the workflow option and the docs (README job list; `docs/operations.md`: run it after deploying this change and after every `labels.csv` change).
- [ ] **Step 4: Run, expect PASS. Commit.** `git commit -m "Add catalog-keys job"`
- [ ] **Step 5: Measure on the local full DB** (owner's OK, no import running): first `--limit 20000` for an estimate, then the full run. Record the runtime and the row counts per source (with key, without key, uncertain) in the evidence report.

---

### Task 8: Disc candidates

**Files:**
- Create: `catalogue/db/migrations/011_disc_candidates.sql`, `catalogue/disc_candidates.py`
- Modify: `catalogue/jobs.py`, `.github/workflows/catalogue-job.yml`, `docs/operations.md`
- Test: `tests/unit/catalogue/test_disc_candidates.py`, `tests/integration/catalogue/test_disc_candidates_job.py`

**Interfaces:**
- Consumes: `record_issue` (Task 6); `title_similarity`, `TITLE_THRESHOLD` (`catalogue/linking.py`).
- Produces:
  - Table `disc_candidate`: `record_a`, `record_b` (`references source_record`, `check (record_a < record_b)`), `catalog_key text`, `relation text` (`'same_label'` or `'parent_child'`), `status text check in ('confirmed','candidate','rejected')`, `evidence jsonb`, `normalizer_version text`, `primary key (record_a, record_b)`.
  - Table `disc_match_decision`: `source_a`, `external_a`, `source_b`, `external_b`, `status in ('confirmed','rejected')`, `label_a`, `catalog_a`, `label_b`, `catalog_b` (raw, for display), `reason`, `decided_by`, `decided_at`, with a unique key on the ordered pair.
  - `PairSide` (frozen): `record_id`, `source_id`, `title`, `recordings: frozenset[int]`, `persons: frozenset[int]`, `year_from`, `year_to`, `uncertain: bool`, `generic: bool`.
  - `evaluate_pair(a: PairSide, b: PairSide, relation: str) -> PairResult(status: str, evidence: dict[str, str])`, a pure function. Evidence names: `shared_matrix`, `title`, `shared_person`, `year_overlap` (support); `years_apart`, `matrices_disjoint` (against).
  - `build(conn, max_group: int = 50) -> dict` (counts). It pairs public records of different sources with an equal `catalog_key` (`same_label`), and records whose `catalog_body` is equal and whose labels are parent and child (`parent_child`). Groups over `max_group` are skipped and counted. Hand decisions are applied last.
  - `record_disc_decision(conn, record_a, record_b, status, decided_by, reason=None) -> None`.
  - `report(conn) -> str`: counts per source pair and status, conflict examples with real rows.
  - Job command `disc-candidates` (builds and then prints the report).

Status rules (spec, "Matching"):

| Condition | Result |
|---|---|
| `matrices_disjoint` or `years_apart` (> 5 years) present | `candidate` |
| `relation == "parent_child"` | `candidate` |
| `uncertain` or `generic` on either side | `confirmed` only with ≥ 2 supports, else `candidate` |
| otherwise ≥ 1 support | `confirmed` |
| no support | `candidate` |
| hand decision | overrides everything |

- [ ] **Step 1: Write failing unit tests for `evaluate_pair`**, one per table row, plus:
  - a shared matrix together with disjoint other matrices is not `matrices_disjoint` (that needs no shared recording at all);
  - title similarity exactly at `TITLE_THRESHOLD` counts as support.
- [ ] **Step 2: Write failing integration tests for `build`.** Insert issue rows directly:
  - BnF `RCA Victor M 1044` and DNB `Aeolian-Vocalion M-1044` → no pair;
  - Discogs `Ducretet Thomson Y 8752` and BnF `DUCRETET THOMSON Y8752` with similar titles → `confirmed`;
  - two records of the same source with equal keys → no pair;
  - a withdrawn record → no pair;
  - placeholder label → no pair;
  - `Victor Red Seal` / `Victor` with equal body → `parent_child`, `candidate`;
  - equal key with disjoint matrices → `candidate` with `matrices_disjoint`;
  - a hand `rejected` survives a second `build`;
  - a second `build` gives identical rows.
- [ ] **Step 3: Run, expect FAIL.**
- [ ] **Step 4: Implement** the migration (schema only), the module, the job and the workflow option.
- [ ] **Step 5: Run, expect PASS**, then the whole suite. Commit: `git commit -m "Build scored disc candidates from catalogue keys"`
- [ ] **Step 6: Run on the local full DB** (owner's OK). Add the report to the evidence document: pairs per source pair and status, runtime, skipped groups. Check the DNB half-disc case (two DNB records, one per side, against one Discogs release). Same-source pairs are excluded by design, so the report counts how many DNB side pairs share a key. This is input for the disc-merge design.
- [ ] **Step 7: Owner checkpoint.** 20 random `confirmed` pairs and 20 conflicts, with real rows. If the owner finds wrong confirmations, tighten the rule in `evaluate_pair` (new test first) before moving on.

---

### Task 9: Search uses the catalogue keys

**Files:**
- Modify: `catalogue/web/search_input.py`, `catalogue/web/queries/search.py`, `catalogue/web/perfcheck.py` (cases)
- Test: `tests/unit/catalogue/web/test_web_search_input.py`, the search integration tests under `tests/integration/catalogue/web/`, `tests/e2e/catalogue/` (search journey, if it covers catalogue numbers)

**Interfaces:**
- Consumes: `default_registry`, `normalize_catalog` (Tasks 2 and 4); `record_issue.catalog_key`, `catalog_body` (Task 6).
- Produces: `ParsedQuery.catalog_keys: frozenset[str]` (with a recognised label) and `ParsedQuery.catalog_bodies: frozenset[str]` (without one). Both replace `catalog_norm`, and `normalise_catalog` is removed. In `_label_prefix`, a prefix counts as a known label if `matrix_family(label) != "generic"` **or** `default_registry().resolve(label).label_id is not None`.

- [ ] **Step 1: Write failing tests.**
  - `parse_query("HMV E. G. 1133").catalog_keys` contains the HMV key with body `EG|1133|`.
  - `parse_query("EG 1133").catalog_bodies == {"EG|1133|"}`.
  - `parse_query("Ducretet Thomson Y 8752")` recognises the label (registry only, no matrix family). Use a test registry with that label via `monkeypatch` on `default_registry`, not the real `labels.csv`.
  - The matrix keys of `"G&T 52034"` are unchanged.
  - Integration: the exact catalogue hit via `record_issue` finds a disc whose `mention.catalog_no` is written `E.G.1133`.
  - One disc → jump.
  - "Typic 1099" with two discs on different unknown labels → list, no jump (Review Focus 5).
  - A placeholder-labelled record is never the jump target.
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement.** The `catalog` branch of `_hit_branches` joins `record_issue i` → `source_record r` with `i.catalog_key = any(%s)` or `i.catalog_body = any(%s)` under `PUBLIC_SQL` and `limit MAX_HITS`. Drop the `regexp_replace` branch. The fuzzy `catalog_no ilike` branch stays.
- [ ] **Step 4: Run, expect PASS**, then the whole suite.
- [ ] **Step 5: Perfcheck on the local full DB** (owner's OK, after Task 7 ran there). Use `python -m catalogue.web.perfcheck` with the catalogue cases added (`HMV DB 2747`, `EG 1133`, `Typic 1099`). Every search stays within its existing budget.
- [ ] **Step 6: Commit.** `git commit -m "Search catalogue numbers by normalised keys"`

---

### Task 10: Wrap-up

**Files:**
- Modify: `README.md`, `docs/operations.md`, the spec (status line: "implemented, see plan"), `docs/catalogue-label-catalog-evidence.md`

- [ ] **Step 1: Docs.**
  - README: what `labels.csv` is, how to propose and review labels (`python -m catalogue.labels propose`), and the jobs `catalog-keys` and `disc-candidates`.
  - `docs/operations.md`: the rollout order after deploy (migrate 010/011 → `catalog-keys` → `disc-candidates`), and that `catalog-keys` must run after every `labels.csv` change. The search falls back to no catalogue hits until `catalog-keys` has run.
- [ ] **Step 2: Full suite.** `docker compose run --rm test` → all passed. Paste the count into the PR.
- [ ] **Step 3: Fresh whole-branch review** (superpowers:requesting-code-review). Fix the important findings, test first.
- [ ] **Step 4: Open the PR.** Include the rollout steps and the evidence numbers. Ask the owner before any staging job runs.
