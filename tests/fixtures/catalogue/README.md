# EERC test fixtures

Subsets of the harvested data under the real file names, so every importer's
`read(data_dir)` works on both. Written by
`python -m catalogue.harvest.extract_fixtures D:\catalogue-data tests\fixtures\catalogue`
(selection: data model implementation plan, Task 2).

- `slub_index.json`, `slub_persons.jsonl`, `dnb_records_full.jsonl`,
  `discogs_shellac_v2.jsonl`: real records from CC0 sources (SLUB via DDB, DNB, Discogs).
- `bnf_records.jsonl`: synthetic, written by hand in the BnF UNIMARC layout; all
  values are invented.
- `dnb_credit_sample.jsonl`: hand-labelled DNB credit lines (245 $c, 500 $a) with
  the expected parsed credits (`name`, `category`, `term`) and the expected link:
  `gnd` (person with that GND), `discogs` (person without GND, by Discogs ID), or
  neither (must stay unlinked). Links follow the linking rule of the person
  normalisation spec, including the owner's decisions V1 and V2.
