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
- `sbn/records.mrc`: 12 real OPAC SBN records (ICCU, CC BY 3.0 IT; source: OPAC SBN)
  in ISO 2709, fetched on 2026-12-13 over Z39.50 (`opac.sbn.it:2100/nopac`,
  `format unimarc`, `find @attr 1=1032 <BID>`, `show 1`, with `yaz-client -m`).
  BIDs and the case each one covers: `DDS1855683` disc with 2 sides and 2 matrices,
  `922` date; `DDS0554632` 2 sides, no matrix, non-sorting title markers;
  `DDS0515474` matrix count differs from side count; `DDS0574564` disc without
  side records; `DDS2072129` side record; `DDS0832434` cylinder; `SBT0083692` LP;
  `LIG0496253` CD; `LO10917548` 78 rpm in 215 without `126`; `DDS1878063` 80 rpm;
  `DDS0223378` "78,26 rpm"; `DDS0557501` cardboard disc.
- `sbn_records.jsonl`, `sbn_done.json`: the in-scope records of `sbn/records.mrc`
  (10; the LP and the CD drop out; plus 5 single lines from the harvest of 2026-12-13 for the
  sides by 464 $v, #253: `DDS0253896`, `DDS0252956`, `DDS0261842`, `DDS0564482`, `LO10867344`)
  and 4 level-2 discs of album sets from live checks of 2026-12-25 (`title-unimarc?id=`, #352):
  `PUV1436823` (2 matrices, no 464, own title "2"), `DDS0466581` (4 units, 2 matrices),
  `REA0337627` (own title "N. 3-4: 2. mov."), `UM10312692` (two 200 $a)
  in the raw harvest form, and a done marker as the
  harvest writes it. Written with `parse_iso2709` and `in_scope` from
  `catalogue.harvest.sbn_marc`, one JSON line per record (`ensure_ascii=False`).

## cce/

Verbatim excerpts of the Internet Archive OCR text of the Catalog of Copyright Entries,
music volumes (US government work, public domain), for the CCE parser tests (#71):
`1910_caps.txt` (catalogofcopyrig53libr), `1929_end_number.txt` and `1929_index.txt`
(catalogofcopyrig243libr), `1940_first_word.txt` (catalogofcopyrig353libr), `1922_bare_number.txt`
(catalogofcopyri173libr, lines 590-735).
