# CCE MVP: parse the music volumes 1906–1946 and measure the gain (#71)

## Intent

GND authority data is thin for US popular and light music (songs, dance music, Broadway,
Tin Pan Alley, arrangements). Work and person recognition is weakest there. The Catalog of
Copyright Entries (CCE), Part 3 "Musical Compositions", names title, composer, lyricist,
arranger, publisher and date for every registered piece, often with full names in the
volume's name index.

The owner wants to know whether the CCE is worth adding as a work source (the third anchor
after GND and BnF, already planned in `2026-12-02-work-level-design.md`). This MVP **only
measures**: it parses the volumes into a fixed snapshot and counts, read-only against the
local database, how many sides and composers would gain from it. The decision whether to put
the CCE into the build is made afterwards, from the report.

Owner decisions (2026-12-24, #71):

- Measure only; no change to the build, the database or the website.
- Volumes 1906–1946 (New Series, Part 3).
- All quality checks automated; no hand-checked samples.

## Current state (local database, 2026-12-24)

- 471,000 sides carry a US label name (estimate by label name: Victor, Columbia, Brunswick,
  Okeh, Edison, Decca, Bluebird, Vocalion, Gennett, Paramount and others; `label` has no
  country). Of these, 93,000 are linked to a GND work, 325,000 only to a local work (built
  from our own titles), 53,000 to none.
- Local works carry the composer only as text (`composer_text`, `composer_key`); none has
  `composer_person_id`.
- Earlier rough measurement (work-level design, 2026-12-02): Discogs titles with composer
  credit, 1925/1929, against two annual volumes: US 33–34 % found, Europe 14–21 %.
- Snapshot: `D:\catalogue-data\cce\djvu_txt\` holds the Internet Archive OCR text of all
  music volumes (196 files, 1.1 GB, list in `volumes.tsv` and `volumes_1891-1906.tsv`).
  This MVP uses the New Series Part 3 volumes July 1906 – 1946 (about 60 files; the 1946
  parts "published", "unpublished", "renewals", "title index" included).

## Goals

1. A parser turns each volume into entries and index lines, and writes one snapshot file
   `D:\catalogue-data\cce\cce-music-1906-1946.jsonl.gz`. **One line is one entry** (one
   registration), with the id `<volume identifier>#<entry number>`. Each entry carries:
   volume identifier, entry number, title, the parent work ("from *Show*"), persons with
   role (words, music, arranger, translator, "words and music") and country, registration
   class and number (`C`, `E pub.`, `E unp.`, `E for.`, `R` …), registration date,
   claimant, pseudonym pairs ("[i. e. …]", "[pseud. of …]", index "pseud. See …"), and the
   raw text it came from. *Builder's call:* the snapshot keeps the facts per entry; grouping
   entries into one CCE piece is a separate step (below), so a later loader can group the
   same way and build one `AnchorWork` per piece.
2. Full names: a person's name as printed in the entry counts (later volumes often print it
   in full). Where the volume has a name index, the index form is attached to the entry
   person when index and entry agree (same entry number, same surname, compatible
   initials). *Builder's call:* the index exists for about 1906–1938 and 1946 (in the
   second-half or a separate file for some years) and is missing in the files for
   1939–1945; the report states per volume whether an index was used.
3. Automated quality figures per volume and in total (see "Quality, automated").
4. A read-only measurement against the local database (see "Measurement") and a Markdown
   report with counts and real rows as examples, posted as a comment in #71.

## Non-goals

- Writing to the `catalogue` database (no migration, no `work` rows, no `mention_work`).
- Changes to the work build, the website or the Azure pipeline.
- Volumes before July 1906 (old series) and after 1946 (Third Series).
- An OCR run of our own: the Internet Archive OCR is the input.
- Linking persons or creating persons; pseudonym pairs are counted, not stored.
- Any review by hand.

## Anti-goals (failure even if it works)

- **Counting wrong matches as gain.** A side counts only when title and a composer or
  lyricist surname agree. Title-only hits are reported separately and never added to the
  gain.
- **A parser that looks good because it drops hard entries.** Every entry number in a
  volume must be accounted for: parsed, or listed as failed with its raw text.
- **Taking time from the launch.** No rebuild, no full data run on the database beyond the
  read-only measurement, nothing on the launch path.

## Approaches

1. **Measure only (chosen).** Parser + snapshot file + read-only measurement script. Cheap,
   reversible, and the snapshot is reusable for approach 2.
2. **CCE as a work anchor in the build now.** Would show results on the website directly,
   but needs the cross-anchor merge with GND (to avoid duplicate works for European pieces)
   and a full rebuild (~3 h), before we know whether it pays. Rejected for the MVP.
3. **All years 1891–1977 at once.** Four print formats (old series mixed with books;
   Third Series parts 5A/5B/5C; 1970s split volumes) for years that matter little for
   shellac. Rejected for the MVP.

## Design

### Parser

Input: the `_djvu.txt` files of the chosen volumes, read line by line.

Layout facts the parser must handle (seen in the files):

- Entries end with the entry number: `[5034` in the early volumes, a bare number at the end
  (`14092`) or on its own line in the later ones; ranges such as `14113-14115`.
- 1906 to mid-1909 (before the 1909 Act): entries grouped under composer headings
  ("Brackett (Frank H.)—Continued"), registration class `C`.
- 1909: the entry number (`[139`, lists `[140, 141`) comes before claimant and
  registration, not at the end.
- 1910: the two print columns are partly interleaved in the OCR; entries that cannot be
  separated count as failed (number coverage shows how many).
- 1946 renewals: own format without entry numbers; parsed as renewal records keyed by
  their registration number.
- 1906 to about 1915: title in capitals followed by `;`. `——` repeats the previous title
  (an arrangement or another edition of the same piece).
- 1920s: role abbreviations `w`, `m`, `w and m`, `w and melody`, `arr.`, `tr.`, and
  `of U. S.` / `of Great Britain` for the author's country. Earlier volumes write it out
  ("words and music by", "text von … musik von").
- 1940s: entries are grouped by first word; the word is printed once as a heading ("I") and
  dropped from each entry ("could use a dream" = "I could use a dream").
- Page furniture between entries: running heads ("CATALOGUE OF COPYRIGHT ENTRIES"), page
  numbers, monthly section heads, the index at the end of the volume.
- OCR noise: `2 ce.`/`2 @`/`2 ¢.` for `2 c.`, `Dee.` for `Dec.`, `EH`/`EK` for `E`,
  `musie`, `ine.`, `U. 8.` for `U. S.`, hyphenated line breaks (`Lux-em- burg`).

The volume name index (`Surname (Given) Title. 1234.`, continuations `—Continued`, cross
references `pseud. See …`) is parsed into (name, title, entry numbers) lines.

The parser is pure code with unit tests on real excerpts from the files (one per layout
era and per noise pattern). It never asks the network.

### Quality, automated

Per volume and in total:

- **Number coverage:** share of entry numbers from the first to the last one in the volume
  that were parsed; gaps and duplicates listed.
- **Field completeness:** share of entries with title, at least one person with a role, a
  registration date and a registration number.
- **Index agreement** (volumes with an index only): share of index lines whose entry number points to a parsed entry
  that names the same surname and a compatible title start. This measures both the entry
  and the index parser against each other.
- **Two scans:** 1923 exists twice (`catalogofcopy183libr`, `catalogofcopyr183libr`); the
  share of entries that parse identically from both is an OCR and parser stability figure.
- **Agent review:** an agent reads 200 random entries (raw text next to the parsed record)
  and marks each field right or wrong; the error rate per field goes into the report.
  Owner allowed agent review (as in #261); nothing is reviewed by hand.

### Measurement (read-only)

Sides in scope: sides with a title whose `mention.label` matches, case-insensitive, the
regular expression that produced the counts above (*builder's call*, kept as a constant in
the code so the report and this spec use the same set; names such as Columbia and
Zonophone also cover non-US issues, so the set is an estimate):

```
^(victor|bluebird|brunswick|okeh|edison|decca|vocalion|gennett|paramount|perfect|banner|
melotone|harmony|cameo|emerson|black swan|romeo|oriole|domino|conqueror|champion|superior|
columbia|montgomery ward|sears|silvertone|grey gull|plaza|regal|pathe actuelle|aeolian)
```

The report also gives the European share (all other sides) for comparison, as in the
2026-12-02 measurement.

**CCE pieces.** Entries are grouped into pieces by (normalised title, sorted surname keys
of the music and words persons). Arrangements (`——` or `arr.` entries of a title) join the
piece of their original. A match is counted per piece, not per entry. For each side
the measurement uses what the work build uses: the title segments from
`catalogue.works.titles` and the composer keys from the authoring credits
(`catalogue.works.build._credits`), normalised with `catalogue.works.text`.

A side **matches** a CCE entry when the normalised title (or a title segment, or the parent
work) equals the entry's normalised title, or reaches trigram similarity ≥ 0.8, **and** at
least one composer key of the side equals the surname key of a CCE person with role music,
words or words and music.

Figures in the report, each split by the side's current state (GND work / local work / no
work):

- sides with at least one match; sides with matches to more than one CCE piece
  (ambiguity, reported, not counted as gain unless all candidates share title and composer);
- sides whose GND work agrees with the CCE match (same composer key, similar title): the
  share is a precision proxy for the matcher;
- local works (grouped by `work_key`) that would get a CCE anchor;
- composers of local works whose name is a surname or initials only and for whom the CCE
  index gives a full name (count + examples);
- pseudonym pairs found, and how many of their names occur in our credits;
- title-only hits (no composer agreement), as a separate number, never in the gain.

Each figure comes with 10 real example rows (side title, label, credits, matched CCE entry
with volume and number).

Runtime: run the measurement first on a 10,000-side sample, extrapolate, and put the
estimate in the plan before the full run (AGENTS.md). Check `pg_stat_activity` before the
run; queries set `statement_timeout`.

### Where things live

- Code: `catalogue/cce/` (parser, quality figures, measurement), tests in `tests/`.
- Commands: `python -m catalogue.cce parse` (writes the snapshot and the quality figures)
  and `python -m catalogue.cce measure` (writes the report). Paths come from arguments or
  environment variables, defaulting to nothing environment-specific in code.
- Data: snapshot and reports in `D:\catalogue-data\cce\` (outside Git).
- Report: posted as a comment in #71.

## Constraints

- CCE is a US government work, public domain.
- The laptop has ~3.8 GB of RAM for Docker: the parser streams per volume; the measurement
  reads sides in batches and holds only the CCE index (title key and surname key, a few
  hundred thousand entries) in memory.
- D: has ~3.4 GB free; the snapshot is expected to be well below 200 MB compressed.
- No Azure runs, no full rebuild, nothing that touches the `eerc_db-data` volume.

## Left to the builder

- Internal structure of the parser (state machine or regular expressions), within the
  layout facts above.
- Exact JSON field names of the snapshot, as long as they map onto `AnchorWork`.
- Choice of the 10,000-side sample (random with a fixed seed).
- Format of the report, within: figures, splits and example rows as listed.
