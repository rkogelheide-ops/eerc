# Harvest scripts

Scripts that fetched the raw data for the catalogue. The data live in
`D:\catalogue-data\` and stay outside Git. Do not run a harvest again unless a
source has to be refreshed; the build (`rebuild/`, `docs/pipeline.md`) reads the
files below.

| Script | Output file | When to run again |
|---|---|---|
| `harvest.py slub <dir>` | `slub_persons.jsonl` (GND credits per item) | after `slub_index.json` changed; resumes where it stopped |
| `harvest.py dnbparts <dir>` | `dnb_records_full.jsonl`, state `dnb_parts_state.json` | to refresh the DNB data; delete both files first for a full new harvest |
| `harvest.py bnf <dir>` | `bnf_records.jsonl`, state `bnf_next_start.txt` | to refresh the BnF data; resumes from the state file |
| `harvest.py dnb <dir>` | `dnb_records.jsonl` | not any more: a single query stops at 100,000 hits; use `dnbparts` |
| `discogs_extract.py <out> <dump>` | `discogs_shellac_v2.jsonl` | for a newer monthly Discogs dump (`discogs_YYYYMMDD_releases.xml.gz`). Release-level `extraartists` keep Discogs' `tracks` value ("A2 to B1"), from which the importer takes the side (#109) |
| `sbn.py <dir>` (container `harvest-sbn`, see below) | `sbn_records.jsonl`, state `sbn_state.json`, marker `sbn_done.json` | for a fresh SBN harvest use a new, empty folder (e.g. `/data/2027-03-01`): in the same folder every finished query counts as done and nothing new is fetched; the same folder is for resuming a broken-off run or after extending `sbn_labels.txt` ; `--fetch-album-discs <old_dir>` fetches the level-2 discs of album sets by ID into a new folder (see SBN below) |
| `extract_fixtures.py <data_dir> <out_dir>` | test fixtures in `tests/fixtures/catalogue/` | when the fixture selection changes |

`slub_index.json` (the DDB item views of the SLUB collection) comes from the
phase-0 export and has no script here.

**DNB complete?** `dnb_parts_state.json` with `{"part": 24, ...}` means all 24
query parts finished, so the DNB harvest is complete. The person lookup that used to be the `wikidata` mode is now
`python -m catalogue.wikidata`.

## Works sources

**GND musical works** (work level v1, `catalogue/works/`). All GND records of type
`MusicalWork` (347,802 on 2026-12-05), streamed from lobid as JSON lines:
`https://lobid.org/gnd/search?q=*&filter=type:MusicalWork&format=jsonl`.

- Licence: CC0 1.0. DNB, <https://www.dnb.de/EN/Professionell/Standardisierung/GND/gnd_node.html>:
  "Both individual data records and the entire data set are freely available at no charge under
  "Creative Commons Zero" (CC0 1.0) license terms." lobid, <https://lobid.org/gnd>: "Die Daten sind
  unter CC0 lizenziert."
- Where: Blob container `wikidata-cache` (env `WIKIDATA_CACHE_CONTAINER`), `works/gnd-musical-works.jsonl.gz`
  plus the marker `works/gnd-musical-works.done.json` (record count, date), uploaded last.
- Command: job `fetch-gnd-works` (the only step of the work level that makes network requests);
  locally `python -m catalogue.works fetch <dir>` writes the same two files into `<dir>`.
- Size and time (measured 2026-12-05 on the first 10,000 records: 3 s, 17 MB raw, 1.5 MB gzip):
  about 600 MB raw / 55 MB gzip and a few minutes for all records.

## SBN (Italian union catalogue, mainly ICBSA)

Issue #151; design `docs/superpowers/specs/2026-12-13-sbn-import-design.md`.

- **Access:** Z39.50 `opac.sbn.it:2100`, database `nopac`, UNIMARC, through `yaz-client`.
  The script runs in its own container: `docker compose --profile harvest run --rm harvest-sbn /data [--limit N] [--report-labels]`.
  `/data` is `<CATALOGUE_DATA_DIR>/sbn` (default `D:/catalogue-data/sbn`).
- **Selection:** a record is kept if `126 $a` starts with `ad` (disc, 78 rpm) or `fu`
  (cylinder), or `215` states 60-100 rpm/giri or "Cilindro". The rule was measured on a
  sample of 3,250 records (#151); "78 rpm" in free text alone missed records.
- **Queries:** labels are searched as a phrase in the publisher index (`@attr 1=1018 @attr 4=1`;
  as words, "M-G-M" matched 491,813 records, as a phrase 410). The server cannot filter by
  carrier, and deep pages time out after ~20 s (from about offset 5,000). So a label with at
  most 2,000 hits is paged directly; a bigger one is searched per year (`--years`, default
  1890-1970) plus its undated rest (`@not` over the years 1800-2030). A year with more than
  2,000 hits (Columbia 1900: 4,368) is split by truncated BID prefix (`DDS0`, `DDS1`, ...);
  the parts must add up to the year's count, otherwise the run stops.
  Side records are not kept; a side whose disc did not turn up gets the disc fetched by ID.
- **Label list:** `sbn_labels.txt`. `--report-labels` writes `sbn_labels_found.tsv`, the
  labels the kept records state (`210 $c`, `071 0_ $c`) that no search covers (a name
  containing a searched label, such as "Disco Grammofono", is covered). Add
  those with at least 5 records and run again; the run resumes and only searches the new
  labels.
- **Gaps:** every page also reports the query's current hit count. If SBN changed the
  result set since the count, the query is paged again from the start. A page that stays
  empty or short after one retry stops the run with an error naming label, year and
  offset. Run again (same folder) to retry from that page.
- **Album discs (#352):** level-2 records with bibliographic level `m` (leader `njm2`) are
  full discs of an album set and are kept; side records (`nja2`) are dropped. To add them to an
  earlier harvest without a full run: `docker compose --profile harvest run --rm harvest-sbn
  /data/<new-date> --fetch-album-discs /data/<old-date>`. It fetches the IDs in the old
  `sbn_state.json` (`sides`) one by one, writes a new self-contained folder (old records plus
  the discs) and a `sbn_done.json` with `supplement_of`; the old folder is not changed. It
  resumes in the same new folder; `--limit N` stops after N requests (to measure the time).
  The new folder must differ from the old one and must be empty or one this mode started; the old
  harvest must be finished (`sbn_done.json`). The new `sbn_state.json` starts as a copy of the old one,
  so a later label run in the new folder resumes (finished queries are skipped) instead of paging again.
  An ID with hits but no record (after one retry) stops the run. Not combinable with `--labels`, `--years`, `--report-labels`.
- **Licence:** CC BY 3.0 IT (strictest documented); attribution "OPAC SBN (ICCU)" with the
  holding library.
- **Size and time** (2026-12-13, #151): 286 labels have hits, 261,795 in all years. The
  sample (10,033 records kept in 888 s, about 1.4 s per request with the 1 s pause) gives
  about 6,400 requests, so roughly 2.5 hours for the full harvest.
