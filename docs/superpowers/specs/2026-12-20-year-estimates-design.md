# Year estimates from catalogue-number neighbours (#227)

Status: design, agreed with the owner on 2026-12-20. Issue #227, parent #100 (work order, package 4: dating).
Owner's order for dating: this first, then the recording year from other mentions (#129).

## Intent

Gate group B (reception curves) fails because most records of the B works carry no date in any
source. B3 ('Wir tanzen Ringelreih'n') has no dated mention at all; carrying years between mentions of
the same recording (#129) adds almost nothing (B1 +2, B3 0, measured on build 15). Labels numbered their
catalogues roughly in time order, so the dated records of a label are their own chronology: a record
without a date gets the year of its dated neighbours in the same numbering, as an estimate with its basis.
Discographers date records this way.

## Rules (decided)

- **Counted by gate B (owner, 2026-12-20, option a).** Gate B counts estimated years. Its text says how
  many years in the curve are estimated.
- **Neighbours:** records of public sources whose own date names one year (`year_to = year_from` or
  null) and that have a disc catalogue key (`record_issue.kind = 'disc'`) with the same label scope and
  prefix (parts 1 and 2 of `catalog_key`, `label:<id>|<prefix>|<number>|<suffix>`) and a numeric number
  within **±100** of the record's number. An estimate never serves as a neighbour (no chains). The
  records of one disc (sides, copies in several sources) with the same number count as one neighbour
  (review finding, 2026-12-21).
- **Estimate:** the median year (lower median) of the neighbours, only if there are **at least 3**
  neighbours whose years span **at most 1** (max - min <= 1). My call from the validation below: it had
  the fewest gross errors.
- **Who gets one:** a public source record none of whose public mentions has a precise year
  (`catalogue.clean.precise_years`). A record with several disc keys takes the key whose estimate has
  the most neighbours (then the first key by `record_issue.position`).
- **Kept apart from the sources' years.** Estimates live in their own table, never in
  `mention.year_from`. The step runs after B4 (recording merges) and B5 (disc candidates), so no merge
  ever reads an estimate.
- **No guard against several number series per label in this version (my call).** The one doubtful case
  in the B3 rows (Odeon 2830 → 1924 for a 1907 operetta) cannot be detected from our own data: no
  dated Odeon numbers near 2830 from 1908 exist. Its basis is visible on the page; hand-curated
  chronologies are approach 2 below, for later.

## Validation (build 15, leave-one-out on dated records)

±100 numbers, span <= 1, >= 3 neighbours. First measured with every record as a neighbour (1900-1914:
80 % exact, 96 % within one year, 2 % off by three or more). That flattered the rule: copies of the
sample's own disc in other sources were neighbours and always right. Measured again as B6 works now
(one neighbour per disc and number, never the sample's own disc):
- dated records 1900-1914: 80 % exact, 95 % within one year, 3 % off by three years or more (500 estimable);
- dated records 1900-1960: 84 % exact, 97 % within one year, 2 % off by three or more (480 estimable).

Gate B with estimates (build 15, B6 SQL and gate queries of this branch in a rolled-back transaction;
a recording with an own one-year date never counts again in an estimated year): 73,791 estimates.
B1 1907: 13, 1908: 12, 1905: 11, 1912-14 average 5 → pass (4 estimated); B2 pass (1 estimated);
B3 1908: 4, 1909: 2 → 1907-08 = 67 % → pass (all 6 estimated); B4 pass (4 estimated).

## Approaches considered

- **1. Build step with its own table (picked, owner 2026-12-20).** Computed by the build, basis stored
  with each estimate, read by website and gate.
- 2. A chronology snapshot (number range → year per label) as reference data, reviewed and hand-curated,
  read by the build like the works snapshot; external discographies could join it. More process than the
  coarse first version needs; stays open as the refinement.
- 3. Computed in the queries at request time: too slow on every work page and gate run.

## Design

**Schema** (schema-only migration): table `record_year_estimate`
- `source_record_id bigint primary key references source_record(id) on delete cascade`,
- `year int not null`, `neighbours int not null`, `year_lo int not null`, `year_hi int not null`,
- `number_lo bigint not null`, `number_hi bigint not null` (range of the neighbours' numbers),
- `catalog_key text not null` (the key it was estimated for).

**Build step** `B6 year estimates`, after B5 and before `ids` (`rebuild/build.py`, `docs/pipeline.md`).
Set-based SQL; empties the table first, so a resumed build gives the same result. Logs the number of
estimates. Runtime measured on the 10,000-record sample and extrapolated before the full build.

**Gate B** (`catalogue/gate/checks.py`): a work-linked mention without an own one-year date counts in the
estimated year of its record. The detail text adds "<k> of them estimated from catalogue numbers".

**Website:** disc lists (`disc_rows`: search results, work and person pages) and the disc page show a
disc without an own year as "ca. 1908"; a disc of several records takes the estimate with the most
neighbours among its public records (then the lowest record id). The text alternative reads "Estimated from 7 dated records with
catalogue numbers 24392-24512 (1907-1908)" (German "Geschätzt aus 7 datierten Einträgen mit
Katalognummern 24392–24512 (1907–1908)"). Work and person lists sort by the same year. The recording
page, the search year filter and the start page figures are unchanged.

## Non-goals

- External chronologies and hand-curated series (approach 2).
- Matrix-number neighbours (catalogue numbers only in this version).
- Estimates for the recording year (#129 comes later and decides whether it uses estimates).

## Done when

- Build step, gate and website as above, with tests; rule in `docs/pipeline.md`.
- Gate B rerun after the next build; numbers on #227 and #100.
- Owner checked a sample of estimates (real rows with their basis).

## Left to the builder

Function and file names, the exact SQL, CSS of the "ca." marker, test data.
