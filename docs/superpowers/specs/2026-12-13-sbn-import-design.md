# SBN (ICBSA) import: design

Issue: #151. Evaluation: #147. Sample findings: comments on #151 (2026-12-13).

## Intent

Add the Italian union catalogue SBN as a fifth source. Most of its 78 rpm holdings are at ICBSA (Istituto Centrale per i Beni Sonori ed Audiovisivi, library code `RM0200`). SBN is the first Italian source. It carries catalogue numbers, matrix numbers (on about 51% of ICBSA discs and 77% of other libraries' discs in the sample), recording dates, and persons with roles and SBN authority IDs. Both serve the research questions (#100): more matrix and catalogue keys to link recordings across sources, and Italian performers who have no GND record.

## Goals

- A harvest script in the repo that fetches all SBN records of the shellac era into a raw snapshot (`sbn_records.jsonl`). It can be resumed, it is polite to the server, and it can be repeated.
- An importer `sbn` that reads the snapshot like the other importers: discs, one mention per side, matrix and catalogue numbers, persons with roles, copies per holding library, source attribution.
- SBN authority IDs as person IDs: persons are created from them and merged with GND/BnF/Discogs persons through Wikidata (property P396).
- Imported on staging; field coverage, totals and overlap with the existing sources posted on #151.

## Scope (owner decisions, 2026-12-13)

- **Carriers:** shellac 78s, cylinders, and other 78 rpm discs (e.g. cardboard). The same scope applies to the whole catalogue (#153).
- **Libraries:** every SBN library, not only ICBSA. The holding is shown per copy.
- **Harvest location:** on the laptop, like the existing harvests. The snapshot is uploaded to Blob Storage under the harvest date, and staging imports from there.
- **Persons:** SBN authority IDs become full person IDs (option 1), not only raw data.

## Non-goals

- Re-harvesting the other sources: that is #153 and its sub-issues.
- Separate SBN side records: the disc record embeds its sides (see "Record structure"), so side records are not fetched as a set.
- Adding Italian labels to `catalogue/data/labels.csv`: labels are changed only by the owner through the propose/review flow, as for every source. Unknown labels still get `record_issue` rows.
- An Azure job for the harvest.

## Anti-goals

- **No selection by a single free-text phrase.** Use the measured rule below; #153 exists because the earlier harvests did that.
- **No silent gaps.** A page that comes back empty while hits remain stops the harvest with an error. It is not only logged.
- **No live SBN or Wikidata calls in the importer.** The importer reads only the snapshot; Wikidata is asked only by the `fetch-authorities` step (AGENTS.md).

## Constraints

- **Access:** Z39.50, `opac.sbn.it:2100`, database `nopac`, record syntax UNIMARC, at most 50 records per present request. No registration. robots.txt allows everything.
- **Licence:** strictest documented licence is CC BY 3.0 IT. Attribution: "OPAC SBN (ICCU)", with the holding library per copy.
- **Deep offsets time out.** The response time grows with the offset. After about 20 s the server returns 0 records, from roughly offset 5,000 (Columbia: offset 2,501 took 15 s, 5,001 took 18 s, 15,001 returned nothing). Every result set must therefore stay small, well below about 4,000.
- **Search options:** the server can search by publisher (`@attr 1=1018`), by single year (`@attr 1=31 <year>`; relations such as `2=1` do not work) and by record ID (`@attr 1=1032 <BID>`, e.g. `DDS0554633`). The physical description (215) is not indexed.
- **AGENTS.md rules:** runtime estimate on about 10,000 records before the full harvest; progress output for long steps; migrations change the schema only (apart from the small `source` row, as in `002_sources.sql`); write only what changed on a repeat run.

## Record structure (UNIMARC, as found in the sample)

- `001`: record ID (`IT\ICCU\DDS\1855683`); `003` permalink `http://id.sbn.it/bid/DDS1855683`.
- **Leader position 8 (hierarchy):** `1` disc with linked sides, `0` disc without side records, `2` side record.
- `071` ind1 `0`: catalogue number (`$a`), label (`$c`; in BnF it is `$b`). `071` ind1 `1`: matrix number per side (`$a`), label (`$c`).
- `100 $a`: positions 9-12 hold the year (as in BnF).
- `126 $a`: coded sound recording data. Positions 0-1 `ad` = disc at 78 rpm; `fu` = cylinder; `ab`/`ac`/`ag` = 33/45 rpm/CD.
- `200`: title. It contains the non-sorting markers `\x88`/`\x89`, which must be stripped.
- `210`: place (`$a`), label/publisher (`$c`), date text (`$d`).
- `215`: physical description, free text, e.g. "1 Disco sonoro | 78 rpm, elettrica | 25 cm", or "1 Cilindro".
- `464`: one per side, with `$1` embedded fields: `001` side record ID, `200` side title (with `$v` side number), `700`/`702`/`712` persons with `$3` SBN authority ID and `$4` relator code (590 performer, 230 composer, 070 author, 250 conductor) plus a free-text role (`$4 T=Tenore`, `orch=Orchestra`).
- `700`/`701`/`702`/`710`/`711`/`712`: persons on the disc record itself.
- `922`: recording year (`$p`), day/month (`$q`, "16/03") and place (`$s`).
- `899`: holding, `$1` library code (e.g. `RM0200`, `MI1342`), `$2` local code.
- The side records carry no matrix number (checked on 4 ICBSA side records).

## Selection rule

A record belongs to the scope if **any** of these holds:
1. `126 $a` positions 0-1 are `ad` (disc, 78 rpm) or `fu` (cylinder);
2. `215` states a speed between 60 and 100 (`rpm`, `giri`, with or without a space, decimal comma allowed: "78,26 rpm");
3. `215` says "Cilindro".

Sample result: rule 1 alone missed 143 records (most of them from non-ICBSA libraries without `126`), rule 2 alone missed 11. Disc records without any speed were LPs. The plan's first task re-measures the rule on the 10,000-record sample, including other `126` codes for cylinders.

## Approaches considered

**Where the harvest runs**
- **A) Laptop, chosen by the owner:** the same pattern as `catalogue/harvest/`, no Azure cost, and the snapshot can be read by every environment after the upload.
- **B) Azure job:** repeatable without the laptop, but needs `yaz` in the image, a workflow change and splitting into jobs below 3 hours. Not worth it for a harvest that runs rarely.

**How to split the result sets**
- **Label × single year, chosen:** each year is small (the largest, Columbia 1900, has 4,368). For Columbia, the years 1890-2026 cover 31,239 of 31,345 hits, and the years up to 1965 hold about half. All 2,116 in-scope records of the sample have a year ≤ 1960.
- **Label only, rejected:** large labels time out beyond offset ~5,000.
- **Holding library × year:** not tested. The label route also finds other libraries' holdings.

**Persons**
- **SBN IDs as person IDs, chosen by the owner:** Italian performers get a person page; merging with GND/BnF persons goes through Wikidata P396, as for Discogs.
- **Names only:** less work now, but most Italian performers would stay unlinked.

**Z39.50 client**
- **`yaz-client` in a small container, my call:** the Python script calls `yaz-client` as a subprocess, which writes ISO 2709 with `-m <file>`, and parses that itself. Debian's `yaz` package is mature; there is no maintained Python Z39.50 library.

## Design

### 1. Harvest: `catalogue/harvest/sbn.py`

Usage: `python -m catalogue.harvest.sbn <outdir> [--labels <file>] [--years 1890-1970] [--limit N]`. It runs in a small container (`catalogue/harvest/Dockerfile.sbn`: Python base image plus Debian `yaz`), started through a Compose service with a profile, so it never starts with `docker compose up`. The repo is mounted read-only and the data folder (`D:/catalogue-data/sbn/`) read-write.

- **Label list:** `catalogue/harvest/sbn_labels.txt`, one search term per line, committed. Its start: the label names and aliases of `catalogue/data/labels.csv` plus the 13 labels of the sample. It is completed by snowballing: after a pass, the labels found in `210 $c` and `071 $c` of in-scope records that are not yet searched are listed with their record counts (`--report-labels`). The builder adds those with at least a threshold count (builder's call, e.g. 5) and runs again until no new label passes it. The list and the counts go on #151.
- **Queries:** per label, first the total hits. Then one query per year in the year range (default 1890-1970), paged with 50 per present request. Then the undated rest of the label. How to reach that rest (e.g. `@not` label with an `@or` over the years, or year `0`/`19..` forms) is tested in the plan's first task. If no form works, the rest is fetched as the label query paged up to the safe depth and the gap is reported. The report gives, per label: total hits, the sum over the years, the rest fetched and the rest missed.
- **Filter:** apply the selection rule; keep in-scope records only. Side records (leader level 2) that match are kept by ID only if their disc does not arrive: after the pass, every side record whose disc is missing has its disc fetched by ID (`@attr 1=1032`), and the disc goes through the filter.
- **Output:** `sbn_records.jsonl`, one record per line in the BnF raw form `{"leader", "cf", "df"}` (so `catalogue.importers.common.marc_fields/subfields` work), de-duplicated by `001` (the same disc is found under several labels). State: `sbn_state.json`, holding the queries done and the last page, so a stopped run continues; written after every page.
- **Politeness and errors:** a pause between requests (default 1 s, to be confirmed by the measurement). Retries with backoff on connection errors. An empty page while hits remain is retried once, then stops the run with an error that names label, year and offset. Each request gets a timeout of 60 s.
- **Progress:** `catalogue.progress.Progress` over the queries (done/total, time left).
- **Done marker:** `sbn_done.json` (record count, date, labels, year range, the per-label report). It is written last, so an import with `--complete` can check that the harvest finished. The importer refuses `--complete` without it.
- **Meaning of `--complete` for SBN (my call):** the snapshot is the truth. The done marker shows that every planned query finished without a gap (the harvest stops on an empty page), so `--complete` is allowed even if the per-label report lists an unreachable undated rest: those records were never imported, so nothing is withdrawn because of them. A later harvest with a longer label list only adds records. A record that no longer turns up (deleted or moved out of scope in SBN) is withdrawn, as for the other sources. The import run prints the number withdrawn. If it is above 1% of the source, the plan's rollout step stops and asks the owner before the staging import continues.

### 2. Importer: `catalogue/importers/sbn.py`

The importer contract of `catalogue/importers/model.py`. `SOURCE_CODE = "sbn"`.

- **`read(data_dir)`:** reads `sbn_records.jsonl` and yields one `SourceRecord` per disc record (leader level 0 or 1). External ID: the `001` value. Side records are not imported on their own.
- **`record_title`:** `200 $a` values joined with " / ", non-sorting markers stripped.
- **`issues`:** every `071` ind1 `0` as `IssueData(label=$c, catalog=$a)`.
- **`derive`:** one mention per side where matrix numbers allow it. The shared flow (`catalogue/importers/flow.py`) keeps one mention per record and raw matrix value (`_merge_equal_keys`; `link_decision` is keyed by external ID and raw value). The importer therefore follows the convention of the Discogs importer, and the flow stays unchanged:
  - **Sides:** `464` fields in order. Side title from the embedded `200 $a`; persons from the embedded `70x/71x`.
  - **Counts equal:** if the number of `071` ind1 `1` fields equals the number of `464` sides, pair them in order (side 1 ↔ first matrix). Each mention gets its side's title, persons and `side` (the `$v` side number).
  - **No matrix** (about half of the ICBSA discs): one mention with an empty `matrix_raw`. Its title is the side titles joined with " / ". Its persons are those of all sides, de-duplicated by name and ID. So the SBN IDs of matrix-less discs still reach the persons; only the side they belong to is lost, and such a mention cannot link to a recording anyway.
  - **Counts differ** (matrices present, but not one per side): one mention per matrix, each with the joined side titles and the persons of all sides.
  - **No `464`** (leader level 0): one mention per matrix (or one with an empty `matrix_raw`), with the disc title and the disc's persons.

  This is my call. The plan counts how often each case occurs.
  - **Label/catalogue number:** the first `071 0_` (`$c`, `$a`), else `210 $c`. The matrix field's `$c` is not used: it sometimes holds the side title (found in the build).
  - **Date:** `922` if present (`$p` year; `$q` day/month as text), else `210 $d`, else the year in `100`. `year_from/year_to` via `parse_year_range`.
  - **Persons:** name `$a` + `$b` (strip the leading ", " of `$b`), role from the relator code `$4` (3 digits) via `catalogue.roles`, with the free-text role as `source_text`. Hint `sbn:<$3 in the Wikidata form>`, e.g. `sbn:DDSV025927` for `IT\ICCU\DDSV\025927`. Disc-level persons apply to every side only when the side has no persons of its own.
  - **Copies:** one per `899 $1` library: the institution name from a small committed map `catalogue/data/sbn_libraries.csv` (code, name; filled for the codes that occur, taken from the ICCU library register (Anagrafe delle biblioteche italiane)), else "SBN library <code>"; the shelfmark is not given; `rism_siglum` only where known.
  - **Catalogue URL:** `003` with `https://`.
- **Registration:** `REQUIRED_FILES["sbn"] = ("sbn_records.jsonl", "sbn_done.json")`, `IMPORTERS`, the `catalogue-job.yml` source options, `disc_merge.SOURCE_ORDER` (after `bnf`), and `works/titles.parse_title` (a side title is one segment, like `dnb`).

### 3. Database

Migration `019_sbn.sql` (renumbered at merge: 018 went to the search figures, #159):
- `insert into source` the row `('sbn', 'OPAC SBN (ICCU)', 'holding', 'CC BY 3.0 IT', 'Fonte: OPAC SBN (ICCU)', true)`.
- `alter table person add column sbn text` with a plain (non-unique) index, like `bnf` and `discogs` (`004_person_id_indexes.sql`). `sbn` does not go into `UNIQUE_IDS`: persons are merged only through GND or Wikidata, as today. SBN has duplicate authority records, and a Wikidata item can carry several P396 values; a unique index would also break `merge_persons`.

### 4. Persons and Wikidata

- **`catalogue/persons.py`:** `sbn` in `PRIMARY` (after `discogs`) and `SCALAR_IDS`. A hint key `'sbn:' || sbn` in `resolve_credits`.
- **`catalogue/authorities`:** `PROPERTIES["sbn"] = "P396"`, `sbn` in `LOOKUP_TYPES`, `SCALAR`, `ID_STEPS` and `ITEM_KINDS` (`wikidata-by-sbn`), so that `fetch-authorities` asks Wikidata for the persons' SBN IDs. `catalogue.wikidata` reads that store and merges persons by Wikidata ID as today. The value format was checked against Wikidata P396 during the build: Wikidata stores the ID without the `IT\ICCU\` prefix and without backslashes (`DDSV025927`, format `\D{2}[A-Z0-3]V\d{6}`), so the importer writes hints and `person.sbn` in that form.
- **Website:** the person page lists the SBN ID with a link to the SBN authority record; `ID_COLUMNS` and the link table in `web/queries/recordings.py`. The link target is checked on opac.sbn.it.
- **Sources page:** shows the new source with licence and attribution from the `source` table, as for BnF. German strings in `messages.po`.

### 5. Tests

- **Unit:**
  - the ISO 2709 parser on a committed fixture (a few real SBN records: disc with sides, disc without sides, side record, cylinder, LP);
  - the selection rule on real `126`/`215` values, including the misses from the sample;
  - `sbn.derive` (sides, the matrix pairing and its fallback, the date order, persons and hints, copies);
  - persons with `sbn` hints;
  - authority steps with `sbn`.
- **Integration:** importing the fixture into a test database (as for the other importers) and the person creation and linking from `sbn` hints.
- **The harvest's network part** is tested with a fake `yaz-client` runner (the subprocess call behind a small interface), including the stop on an empty page and the resume from the state file.

### 6. Rollout

1. **Sample:** run the harvest locally with `--limit` on about 10,000 records. Measure records per second, the in-scope share and the field coverage. Extrapolate the full runtime and post it on #151 before the full harvest (AGENTS.md). Take the label snowball rounds from this sample.
2. **Full harvest** on the laptop (with the owner's OK, overnight if needed). Post the totals on #151.
3. **Local import** of the snapshot. The local database is shared: check `pg_stat_activity` first and ask the owner (AGENTS.md).
4. **Merge** the pull request. Upload the snapshot to Blob under the harvest date.
5. **Staging**, with the owner's OK for each job: `migrate`, `import sbn <date> --complete`, `fetch-authorities` (the new `sbn` step), `wikidata`, `person-names`, `catalog-keys`, `disc-candidates`. Post the overlap with the existing sources on #151. The order and run times go into `docs/operations.md`.

## Left to the builder

- The threshold for the label snowball and the cut-off year (default 1970; the sample suggests 1960 would lose nothing).
- The pause between requests, once measured.
- How to fetch the undated rest per label (see "Queries").
- Library names for `sbn_libraries.csv` and the SBN authority link format.
- The exact Compose service and the image base (follow the existing `Dockerfile` stages if that is simpler).
