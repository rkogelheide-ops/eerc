# Harvest scripts

Scripts that fetched the raw data for the catalogue. The data live in
`D:\catalogue-data\` and stay outside Git. Do not run a harvest again unless a
source has to be refreshed; the importers (`python -m catalogue.importers`) read
the files below.

| Script | Output file | When to run again |
|---|---|---|
| `harvest.py slub <dir>` | `slub_persons.jsonl` (GND credits per item) | after `slub_index.json` changed; resumes where it stopped |
| `harvest.py dnbparts <dir>` | `dnb_records_full.jsonl`, state `dnb_parts_state.json` | to refresh the DNB data; delete both files first for a full new harvest |
| `harvest.py bnf <dir>` | `bnf_records.jsonl`, state `bnf_next_start.txt` | to refresh the BnF data; resumes from the state file |
| `harvest.py dnb <dir>` | `dnb_records.jsonl` | not any more: a single query stops at 100,000 hits; use `dnbparts` |
| `discogs_extract.py <out> <dump>` | `discogs_shellac_v2.jsonl` | for a newer monthly Discogs dump (`discogs_YYYYMMDD_releases.xml.gz`) |
| `extract_fixtures.py <data_dir> <out_dir>` | test fixtures in `tests/fixtures/catalogue/` | when the fixture selection changes |

`slub_index.json` (the DDB item views of the SLUB collection) comes from the
phase-0 export and has no script here.

**DNB complete?** `dnb_parts_state.json` with `{"part": 24, ...}` means all 24
query parts finished, so the DNB harvest is complete and an import may run with
`--complete`. The person lookup that used to be the `wikidata` mode is now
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
