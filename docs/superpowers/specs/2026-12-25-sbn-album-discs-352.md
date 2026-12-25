# SBN: harvest the discs of album sets (#352)

Issue: #352. Related: #252, #253 (sides, on branch `feature/sides-253`, not merged: this design is written for the code "after #253"), #251. Counts and live checks: the comment of 2026-12-25 on #352.

## Why

`keep()` in `catalogue/harvest/sbn.py` drops every level-2 record (leader position 8 = `2`) and only notes child -> parent in `sbn_state.json` (`sides`). Level-2 records are of two kinds, told apart by leader position 7 (the bibliographic level):

- **Side records** (`nja2`): only title, 463 back-link, work data and credits; no 071, no 215, no 210. Nothing in them is missing from the disc's 464 units. Dropping them is right.
- **Discs of album sets** (`njm2`, in a few cases `nim2`): a full disc of its own, with catalogue number (071 ind1 0), matrices (071 ind1 1), 210, 215 and a 461 link to the album record. These are dropped today and missing from the build.

## Counts (harvest of 2026-12-13)

From `D:\catalogue-data\sbn\2026-12-13\sbn_state.json` and `sbn_records.jsonl` (36,412 records: 23,856 level 1, 12,556 level 0). `sides` holds 1,562 level-2 records in 377 distinct parents. The state file does not store the leader, so the two kinds were told apart by exclusion: 63 of the 1,562 appear in the 464 of a harvested disc (these are side records); the other **1,499 are album discs** (by 341 albums; 41 albums have one disc, 80 have two, the largest 20):

| Parent of the 1,499 | Count |
|---|---|
| Album record harvested, without 464 | 1,407 (under 307 of the 311 level-1 records without 464) |
| Album record harvested, with 464 (the album lists its own sides) | 33 |
| Album record not harvested (out of scope or not found) | 59 (under 25 album IDs, e.g. DDS1583551 "Canto gregoriano") |

None of the 1,499 has a level-2 parent (no album disc was found only through its own sides). 301 of the 316 harvested parents have no matrices and 202 have no catalogue number; so the discs add the numbers and matrices the albums lack. 15 albums already list all matrices of their discs (e.g. DDS0513212, 4 discs, 18 matrices); for those the discs partly repeat what the album record says.

How they were reached: not by the ID fetch (that only fetches parents of sides, `sides_pass`). They came out of the label queries (publisher search 1=1018, year by year), because an `njm2` carries its own 210 $c label like any disc; `keep()` saw them and discarded them. Side records have no 210 (the live side DDS0466582 has none), so the label queries rarely find them: only 63 of the 1,562 are sides, and none of the 1,499 is the side of another entry in the list. So the state file's ID list is a ready list for a fetch by ID (`id_query`, `@attr 1=1032 <BID>`, already used by `sides_pass`).

## Live check (5 requests, 1.5 s apart, `title-unimarc?id=`, plus 1 for a side)

| ID | Leader | 071 ind1 0 | 071 ind1 1 | 215 | Link to album | Own 464 |
|---|---|---|---|---|---|---|
| PUV1436823 | njm2 | DB3823 | 2A032809, 2A03808 | 1 disco sonoro, 78 rpm | 461 -> PUV1436819 (album title in the link) | no |
| REA0337627 | njm2 | AW78 | 60728, 60729 | 1 disco sonoro, 78 rpm | 461 $v2 -> DDS0513212 | no |
| UM10312692 | njm2 | DB1330 | 208072, 208073 | 78 rpm | 461 $v3 -> UM10312689 | no |
| DDS0466581 | njm2 | AW253 | 321684, 321685 | 78 rpm | 461 -> DDS1583551 (not harvested) | yes, 4 units with $v 1-4 |
| DDS0478024 | **nim2** | E307 | WB3547, WB3572 | 78 rpm | 461 -> DDS1945374 | no |
| DDS0466582 (side) | nja2 | none | none | none | **463** -> DDS0466581 | n/a |

So: the album link of a disc is **461** (`parent_id()` already reads 461 and 463); the 461 field embeds the album's title and credits and, as `$v`, the disc's number in the set. A disc's own 200 is often only a fragment ("2", "N. 3-4: 2. mov.") and the real work title is in the 461. Most have exactly two matrices and no 464.

## Goals

- The harvester keeps level-2 records that are discs (bibliographic level `m`) and still drops side records (`a`).
- The importer treats them as ordinary discs.
- The album discs reach the build with their catalogue numbers and matrices.

## Non-goals

- No change to how sides inside one disc are found (that is #253).
- No album page or album grouping on the website. The album link is kept as context in the raw record only (461 stays in the payload).
- No new search to find album discs that no label query reached (see open questions).

## Design

### Harvester

- A level-2 record whose leader position 7 is `m` and that is in scope is written to `sbn_records.jsonl` like any disc (de-duplicated by BID). A level-2 record of any other level (`a`) stays dropped.
- The `sides` map in the state keeps recording every level-2 child -> parent (including the discs now written), because `sides_pass` uses it to fetch an album record that did not turn up. Unchanged behaviour for the album records.
- New helper `is_disc_level2(record) -> bool` in `sbn_marc.py` (level `2` and `leader[7] == "m"`).
- **Fetch-only mode** `--fetch-album-discs <old_dir>`: reads `sides` from `<old_dir>/sbn_state.json`, skips the BIDs already in `<old_dir>/sbn_records.jsonl`, fetches the rest one by one by ID (`id_query`, one record per request, the existing retry and pause rules), keeps those that are discs, and writes a **new self-contained harvest folder**: first a copy of the old `sbn_records.jsonl`, then the new records appended, plus its own state and a `sbn_done.json` with `"supplement_of": "<old date>"`. The old folder is not touched. Output is a new harvest date, as the issue asks.
  - It fetches all 1,562 listed IDs, not only the 1,499 guessed ones: the leader decides, not the exclusion rule, and the 63 side records cost about a minute.
  - Resume: the state file records the IDs done, as `sides_pass` does today (`done` holds `id_query(...)`).
- A full re-harvest with the changed `keep()` also works with no further change and is what the next regular refresh does.

### Importer (`catalogue/importers/sbn.py`)

- `read()` yields level `0`, `1` and level `2` records that are discs (`is_disc_level2`). Side records can no longer be in the file, so no extra guard is needed.
- `derive()`: an album disc is an ordinary disc; no own mention type. After #253 the rules apply as they are:
  - with its own 464 units (DDS0466581): sides by `$v`, as any disc;
  - without units, one 200 $a, two 071 ind1 1: today and after #253 this gives one mention per matrix with side null. This is the common case (about 4 in 5 samples). Proposed addition, in the spirit of the rule decided on #253 ("where the source does not name the side, the order gives A/B, marked uncertain"): a **level-2 disc without units and with exactly two matrices** gets the two matrices as side A and B in order, `side_uncertain`, `side_raw` = `"071$a"`. This is a decision for the owner (open question 1). Without it, these discs show two matrix-only mentions and no sides, which the #253 page handles (blocks without a side keep today's layout).
- **Title context.** The album record is not needed to read the disc: the 461 in the disc carries the album title. When the disc's own title is only a number or an "N. n: mov." fragment, the mention title becomes `<own fragment> (<461 $a>)`, so the page does not show a recording called "2". Rule (proposed, open question 2): use the 461 title as the title when the own 200 $a, stripped of punctuation, has no word of three letters or more. Credits: own 7xx, else the 461 credits as today's `unit_persons` fallback does for the disc credits.
- Catalogue number and label: unchanged (`071 ind1 0`, then 210 $c).
- The album record (level 1, harvested already) stays a disc entry of its own, as today. Where it lists all matrices itself (15 albums, 33 album records with 464), its discs repeat matrices; the disc merge (#254) is where that is judged. To measure after the build, not before: merged and unmerged counts of SBN discs before and after, and the number of SBN mentions per matrix key.

### Fixtures and tests

- `tests/fixtures/catalogue/sbn_records.jsonl` gets two album discs (PUV1436823 as a two-matrix disc, DDS0466581 with units) and one side record; `extract_fixtures.py` keeps level-2 discs.

## Runtime and disk

Measured: the full harvest of 2026-12-13 took 4 h 13 min (folder created 15:11, done marker 19:24; 2,064 queries, 36,412 records, 106 MB, about 2.9 KB per record). Per-ID fetch is not measured; the harvest takes a pause of 1.0 s plus one `yaz-client` start (connect, init, find, show) of an assumed 1 to 2 s.

| Approach | Requests | Time | Disk |
|---|---|---|---|
| Targeted fetch of the 1,562 IDs | 1,562 | 1,562 x 2-3 s = 52-78 min (estimate; to be measured on 20 IDs first) | 106 MB copy + ~4.5 MB new (1,499 x 3 KB) = ~111 MB on D: (3.6 GB free) |
| Full re-harvest with the changed `keep()` | about 2,100 queries, 4.2 h | about 4.2 h | ~111 MB |
| Targeted fetch in batches (`@or` of 40 ID queries per request) | about 40 | about 5 min | same; untested with the server, only worth it if the single fetch is too slow |

Both are far below the limits that matter: this is a local harvest, not a pipeline job (the pipeline reads the harvest files), D: needs about 111 MB, and the load on opac.sbn.it is about 1 request per 3 s, as in the first harvest.

## Approaches

1. **Targeted fetch of the listed IDs into a new folder (recommended).** About an hour instead of four, about 1,560 requests instead of 2,100 queries with up to 50 records each, no new load on the label searches, exact (the IDs are those the first harvest saw), and the old harvest stays valid. Drawback: it does not find anything the first harvest did not see (same for approach 2 in practice: same queries). The changed `keep()` is in the code anyway, so the next full harvest includes them without a special mode.
2. **Full re-harvest** with only the `keep()` change. Simplest code (no new mode), but 4 h, a full pass over a public server, and a risk that SBN changed the result sets since December so the folder differs in other ways; that would mix two changes in one build.
3. **Parse the album records for the disc IDs.** Rejected: album records without 464 do not list their discs (the discs link up with 461, not the album down).

## Open questions for the owner

1. Order-based A/B for a level-2 disc with two matrices and no units (uncertain)? Default if not decided: no, they keep side null.
2. Use the 461 album title when the disc's own title is just a number or movement fragment?
3. Albums whose discs no label query found (4 of the 311 level-1 records without 464 got none) are accepted as a gap; a count would need a search by 461 link, which Z39.50 UNIMARC may not index.
4. Run the targeted fetch locally (about an hour, no database) after the code is merged, or let the next staging build do it? It is a harvest: not started without the owner's OK.
