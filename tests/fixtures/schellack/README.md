# Shellac catalogue test fixtures

Subsets of the harvested data under the real file names, so every importer's
`read(data_dir)` works on both. Written by
`python -m schellack.harvest.extract_fixtures D:\schellack-daten tests\fixtures\schellack`
(selection: data model implementation plan, Task 2).

- `slub_index.json`, `slub_persons.jsonl`, `dnb_records_full.jsonl`,
  `discogs_shellac_v2.jsonl`: real records from CC0 sources (SLUB via DDB, DNB, Discogs).
- `bnf_records.jsonl`: synthetic, written by hand in the BnF UNIMARC layout; all
  values are invented.
