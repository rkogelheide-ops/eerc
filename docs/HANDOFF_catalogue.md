# Handoff: EERC (state 2026-11-30 evening)

## Next step for a fresh session

The data model plan (`docs/superpowers/plans/2026-11-30-catalogue-data-model.md`,
16 tasks), the frontend v1 (PR #10) and the link status split
(`docs/superpowers/plans/2026-11-30-catalogue-link-status.md`) are done; branch
`feature/catalogue-review` goes to `main` by pull request. Next: the approved
production plan `docs/superpowers/plans/2026-11-30-catalogue-production-phases-1-2.md`
(drop the favorites app, rename to eerc, Azure staging with import jobs).

Background, if needed, in this order:
1. `docs/superpowers/specs/2026-11-30-catalogue-production-design.md` (what comes next)
2. `docs/superpowers/specs/2026-11-30-catalogue-data-model-design.md` and
   `docs/superpowers/specs/2026-11-30-catalogue-link-status-design.md` (data model)
3. `docs/superpowers/specs/2026-11-29-catalogue-frontend-design.md` (website)
4. `docs/catalogue-import-report.md` (full import, persons, title threshold, performance)
5. `docs/BRIEFING_catalogue.md` (goal, principles 1–6)

## Data model: done

- Code in `catalogue/` (importers, linking, decisions, renormalize, persons, wikidata,
  figures) and the website in `catalogue/web/`; migrations 001–006 in
  `catalogue/db/migrations/`.
- Local database `catalogue` (CATALOGUE_DATABASE_URL=postgresql://eerc:dev-password@localhost:5432/catalogue),
  full data: 909,772 source records, 1,339,042 mentions, 684,824 recordings,
  179,767 persons, 3,854,773 credits; normaliser version 5; migrations up to 006.
- Rebuild from the files in `D:\catalogue-data\` (README, "EERC catalogue"):
  `python -m catalogue.db.migrate`, the four imports
  (`python -m catalogue.importers {slub,dnb,bnf,discogs} D:/catalogue-data --complete`;
  each also creates persons, links credits and stores the public figures), then
  `python -m catalogue.wikidata D:/catalogue-data/wikidata_cache`.
- BnF `801 $b` check: all 86,874 BnF records are catalogued by the BnF itself
  (`FR-751131015`), no partner records; nothing to exclude.
- Performance: `python -m catalogue.web.perfcheck`; all targets met warm (report,
  section "Performance"); name searches for well-known performers have the least margin.
- Open items: `docs/catalogue-matrix-backlog.md` (matrix normalisation), GND `sameAs`
  via lobid for persons missing in Wikidata, works/pseudonyms/corporate bodies
  (design section 2 non-goals; owner requirements in the frontend design 9.5).

## Work level v1 (2026-12-05, data model only)

- Plan `docs/superpowers/plans/2026-12-05-work-level-v1.md` (spec
  `docs/superpowers/specs/2026-12-02-work-level-design.md`); code `catalogue/works/`, migration 012.
- GND musical works as anchors (347,802), composer-gated matching of side titles, local works
  for the rest; jobs `fetch-gnd-works` -> `load-works` -> `build-works` (order, runtimes:
  `docs/operations.md`; local numbers and review samples: `docs/catalogue-works-v1-report.md`).
- Local database: migration 012 applied and GND works loaded on 2026-12-05; `build-works` ran only
  as dry runs (no links stored yet). First full build: about 65 min locally, 1.5-2.2 h on staging.
- Next: owner review of the samples and the test list (`docs/works-testlist.md`); staging rollout
  with the owner's OK; website (work page, recording/person pages, search) in its own plan;
  then BnF works (v2) and the Catalog of Copyright Entries (v3).

## Goal in one line

A website where you enter a shellac recording (label + matrix number, title, person)
and see everything the open sources know about it, where a copy survives and where it
can be heard. Value comes from linking scattered sources, not from own cataloguing.

## Conventions

- Comments in `catalogue/` are normal professional comments, not teaching style.
- Owner decisions: all shellac, no period cut; candidates shown marked; review view
  waits for Keycloak; start small, model grows with the frontend.

## Sources (complete harvests, 2026-11-29/30)

| Source | Records | Matrix | Persons | Copies / audio |
|---|---|---|---|---|
| SLUB via DDB API v2 | 14,118 | ~95 % | GND IDs in full records (3,159 persons) | all digitised (DDB item page) |
| DNB SRU | 327,766 (323,392 music recordings, 292,122 with matrix; 4,371 reproduction records) | ~90 % | free text only | ~4,400 digitised (access to check) |
| BnF SRU | 86,876 | 35 % | BnF authority IDs, 8,637 with ISNI | ~17 % via Gallica |
| Discogs dump Nov 2026 (CC0) | 481,014 shellac releases | 67 % | Discogs artist IDs (in v2 extract) | none (documentation only) |

Authority coverage via Wikidata (measured): SLUB GND 92.5 % of persons / 97.9 % of
credits; BnF ISNI 74 % / 84 %. Details in design section 9.

Matrix normalisation: 1.42M matrix values in total; 471,362 (33 %) parse with a
researched rule since v2 (was 27 %). Shape analysis per label: `D:\catalogue-data\matrix_patterns_report.md`.
Literature research on matrix numbering per label (≈70 sources, rules with citations,
parser implications): `D:\catalogue-data\reports\Matrizennummern Schellack nach Label.md`.
Improving `normalize_matrix` with that research is a separate later task, not part of
the data model plan; the concrete list (incl. three known bugs) is
`docs/catalogue-matrix-backlog.md`.

## Data on disk (not in Git)

`D:\catalogue-data\`:
- `slub_index.json` (search index), `slub_persons.jsonl` (persons + GND per item)
- `dnb_records_full.jsonl` (complete, harvested in label partitions; de-duplicate by
  IDN). `dnb_records.jsonl` is a truncated first attempt and must not be used.
- `bnf_records.jsonl` (complete)
- `discogs_shellac.jsonl` (first extract, names only, do not import)
- `discogs_shellac_v2.jsonl` (re-extract with artist/label IDs, identifier
  descriptions, tracks; complete 2026-11-30: 481,014 lines, 599 MB, job reported
  "done: 19,575,942 releases, 481,014 shellac")
- `raw/discogs_20261101_releases.xml.gz` (10.6 GB dump, local copy)
- `works/gnd-musical-works.jsonl.gz` + `.done.json` (GND works snapshot of 2026-12-05,
  `python -m catalogue.works fetch`; the copy for staging lives in Blob Storage, `works/`)
- `scripts/` (harvest and analysis scripts; to be moved into `catalogue/harvest/`)

Do not start harvests again; all source data is on disk.
