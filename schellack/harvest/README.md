# Harvest scripts

Scripts that fetched the raw data for the shellac catalogue. The data live in
`D:\schellack-daten\` and stay outside Git. Do not run a harvest again unless a
source has to be refreshed; the importers (`python -m schellack.importers`) read
the files below.

| Script | Output file | When to run again |
|---|---|---|
| `harvest.py slub <dir>` | `slub_persons.jsonl` (GND credits per item) | after `slub_index.json` changed; resumes where it stopped |
| `harvest.py dnbparts <dir>` | `dnb_records_full.jsonl`, state `dnb_parts_state.json` | to refresh the DNB data; delete both files first for a full new harvest |
| `harvest.py bnf <dir>` | `bnf_records.jsonl`, state `bnf_next_start.txt` | to refresh the BnF data; resumes from the state file |
| `harvest.py dnb <dir>` | `dnb_records.jsonl` | not any more: a single query stops at 100,000 hits; use `dnbparts` |
| `discogs_extract.py <out> <dump>` | `discogs_shellac_v2.jsonl` | for a newer monthly Discogs dump (`discogs_YYYYMMDD_releases.xml.gz`) |
| `extract_fixtures.py <data_dir> <out_dir>` | test fixtures in `tests/fixtures/schellack/` | when the fixture selection changes |

`slub_index.json` (the DDB item views of the SLUB collection) comes from the
phase-0 export and has no script here.

**DNB complete?** `dnb_parts_state.json` with `{"part": 24, ...}` means all 24
query parts finished, so the DNB harvest is complete and an import may run with
`--complete`. The person lookup that used to be the `wikidata` mode is now
`python -m schellack.wikidata`.
