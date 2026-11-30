# Handoff: shellac catalogue (state 2026-11-30 midday)

## Next step for a fresh session

Execute the implementation plan
`docs/superpowers/plans/2026-11-30-schellack-data-model.md` (16 tasks, two stages)
with the superpowers `subagent-driven-development` skill (owner's choice). It
implements the approved data model design
`docs/superpowers/specs/2026-11-30-schellack-data-model-design.md`. The frontend
implementation plan waits for this. Stage 2 needs the finished Discogs v2 extract
(see "Data on disk") and one owner input: title pairs for the similarity
threshold (plan Task 15). BnF licence resolved 2026-11-30 (design section 10).

Background, if needed, in this order:
1. `docs/superpowers/specs/2026-11-30-schellack-data-model-design.md` (what to build)
2. `docs/superpowers/specs/2026-11-29-schellack-frontend-design.md` section 6–7 (what the frontend needs, code layout `schellack/web/`, own database and compose service)
3. `docs/BRIEFING_schellack-katalog.md` (goal, principles 1–6)
4. `docs/schellack-phase0-report.md` (sources and measurements)
5. Existing code: `schellack/matrix.py` + `tests/unit/test_matrix.py`; repo patterns in `database.py`, `compose.yaml`, `tests/helpers.py` (`_test` database guard), `Dockerfile`

## Goal in one line

A website where you enter a shellac recording (label + matrix number, title, person)
and see everything the open sources know about it, where a copy survives and where it
can be heard. Value comes from linking scattered sources, not from own cataloguing.

## State

- Branch `feature/schellack-katalog` (committed: 82159a8 feasibility + matrix,
  638bbdb frontend design, d06a868 data model design). Not pushed yet.
- `schellack/matrix.py`: `normalize_matrix(label, raw)`, `NORMALIZER_VERSION = "2"`
  (backlog items 1–6 done, commit 5e7bf4d), 131 unit tests.
- Preview page (private artifact): https://claude.ai/artifact/GDeYtbGfeHRBxzVhFKN6Eh
- Owner decisions: all shellac, no period cut; candidates shown marked; review view
  waits for Keycloak; start small, model grows with the frontend.
- Comments in `schellack/` are normal professional comments, not teaching style.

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
researched rule since v2 (was 27 %). Shape analysis per label: `D:\schellack-daten\matrix_patterns_report.md`.
Literature research on matrix numbering per label (≈70 sources, rules with citations,
parser implications): `D:\schellack-daten\reports\Matrizennummern Schellack nach Label.md`.
Improving `normalize_matrix` with that research is a separate later task, not part of
the data model plan; the concrete list (incl. three known bugs) is
`docs/schellack-matrix-backlog.md`.

## Data on disk (not in Git)

`D:\schellack-daten\`:
- `slub_index.json` (search index), `slub_persons.jsonl` (persons + GND per item)
- `dnb_records_full.jsonl` (complete, harvested in label partitions; de-duplicate by
  IDN). `dnb_records.jsonl` is a truncated first attempt and must not be used.
- `bnf_records.jsonl` (complete)
- `discogs_shellac.jsonl` (first extract, names only, do not import)
- `discogs_shellac_v2.jsonl` (re-extract with artist/label IDs, identifier
  descriptions, tracks; complete 2026-11-30: 481,014 lines, 599 MB, job reported
  "done: 19,575,942 releases, 481,014 shellac")
- `raw/discogs_20261101_releases.xml.gz` (10.6 GB dump, local copy)
- `scripts/` (harvest and analysis scripts; to be moved into `schellack/harvest/`)

Do not start harvests again; all source data is on disk.
