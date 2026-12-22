# Persons without GND or Wikidata matched to the GND by name (#136)

## Intent

Most persons in the catalogue reach the GND only through their source: DNB and SLUB records
carry the GND ID, and Discogs, BnF and SBN IDs lead to it through a Wikidata item. When the
source gives only a name and a Discogs ID, and Wikidata does not carry that Discogs ID, there
is no path.

Example: Edvard Moritz is on one Discogs release (14046964, 1941) as a performer, Discogs
artist 7337203. Wikidata has him (Q2346112), but without the Discogs ID. The GND has exactly
one music person of that name, 1024128849 (1891–1974).

With a GND ID a person gets:
- life dates and a profile (#116);
- a Wikidata item through the next `fetch-authorities` run;
- a merge with the catalogue's existing GND person of the same ID.

## Goals

- A person row of kind `person` without GND and without Wikidata gets a GND ID when exactly
  one music person of the GND fits its name and its years.
- If another row already holds that GND ID, the two rows are merged instead of failing on
  `person_gnd_key`.
- The candidates come from a snapshot of the GND's music persons, fetched by its own job.
  The build asks no service.
- A read-only report gives the owner a sample of real rows before the build: the person, its
  records, the candidates and the outcome.

## Non-goals

- Persons that already have a Wikidata ID but no GND. Wikidata is their path (#61).
- Ensembles and placeholders (#64): never matched.
- Names that are only a surname ("Kahn"), only initials ("J. Young"), or several persons in
  one credit ("Collins And Harlan", "Hammerstein - Kern"). They stay unmatched and are counted.
- Fuzzy name matching or transliteration rules. Spellings meet only through the GND's own
  name variants ("Rachmaninoff, Sergei" is a variant of "Rachmaninov, Sergej Vasilʹevič").
- Showing anything new on the website. A matched person looks like every other GND person.

## Anti-goals

- A wrong link. When in doubt, no link: several fitting candidates, a candidate without life
  dates, or dates that do not fit all mean no link.
- A lookup at lobid during the build.

## Measured (2026-12-22, local database before the build with #62 and #64; read-only)

- Persons: 213,382. With a Discogs ID: 181,377. None has no ID at all.
- Without GND and without Wikidata: **185,783**, with 1,616,685 public credits (43 % of all
  3,764,763). The top 10,000 of them by credits hold 52 % of those credits, the top 50,000
  hold 81 %.
- Many of the top rows are ensembles ("Victor Symphony Orchestra") or duplicates of GND
  persons ("Sergei Rachmaninoff"). The next build (#62, #64) changes these numbers.
- The local person IDs are not stable yet (#199): 120815 from the issue is "Mani (3)" today,
  and Edvard Moritz is 128977.

GND music persons (lobid, `type:Person`):
- subject category 14.4p (music): 95,584;
- music occupation (list below): 299,976;
- either: **314,137**.

Of 2,896 GND persons already in our catalogue (sample), only 36 % are in 14.4p. Most of the
others have no subject category but a music occupation (Musiker 592, Komponist 550,
Sänger 184 …). The owner chose the pool "14.4p or a music occupation", without actors and
writers (2026-12-22).

Snapshot fetch: streaming 10,000 records took 29 s (48.9 MB raw). So 314,137 records take
about **15 minutes** and 1.5 GB raw, far less once only the needed fields are kept.

Rule sample (spike, lobid searched by name, the same pool and date rule as below): the top
1,000 persons without GND or Wikidata whose name is not an ensemble name:

| Outcome | Persons |
|---|---:|
| no candidate (composite credits, engineers, persons not in the GND) | 629 |
| only one word | 152 |
| **linked: exactly one fitting candidate** | **121** (35,253 of 246,185 credits) |
| given name only initials | 43 |
| candidates without life dates only | 32 |
| several candidates fit | 10 |
| candidates whose dates do not fit | 13 |

Examples of links:
- Henry Burr → 1217250875 (1885–1941, Sänger);
- Vernon Dalhart → 135456622;
- Sergei Rachmaninoff → 118641832 (through the variant name);
- Billie Holiday → 118706454;
- Percy Faith → 134369912.

Examples of "several fit":
- Peter Kreuder: father and son;
- Wilhelm Grosz: two GND records, one under the pseudonym Hugh Williams.

All rows are in `D:\catalogue-data\reference\issue-136\spike-top1000.csv`.

## Approaches

1. **Snapshot of all GND music persons, matched in the build (chosen by the owner).** A job
   streams the pool from lobid into one file, the same way as the GND works snapshot
   (`fetch-gnd-works`). The build matches every person against it in memory. There are no
   requests per person, and new persons from later harvests need no new fetch.
2. Per-name lookups into the authority store. Rejected: several hours of requests, another
   fetch for every new name, and the result depends on how lobid's search treats our
   spelling.
3. Matching through Wikidata names. Rejected: the cases in question are the ones Wikidata
   links badly, and #136 wants the GND.

## Snapshot

- **Job** `fetch-gnd-persons` (new command in `catalogue.jobs`, the workflow and
  `docs/operations.md`):
  - It streams `https://lobid.org/gnd/search?q=<POOL>&filter=type:Person&format=jsonl`.
  - It writes `persons/gnd-music-persons.jsonl.gz` plus a marker file to the
    `wikidata-cache` container.
  - It reuses the completeness check of `catalogue/works/snapshot.py`: the record count
    against `totalItems` with a tolerance, the marker written last, and retries. The shared
    parts are generalised rather than copied.
  - Locally it runs only with the owner's OK: `D:/catalogue-data/persons/gnd-music-persons.jsonl.gz`.
- **POOL:**
  - `gndSubjectCategory.id:"https://d-nb.info/standards/vocab/gnd/gnd-sc#14.4p"`, OR
  - `professionOrOccupation.label` in: Musiker, Musikerin, Komponist, Komponistin, Sänger,
    Sängerin, Opernsänger, Opernsängerin, Dirigent, Dirigentin, Pianist, Pianistin, Geiger,
    Geigerin, Violinist, Violinistin, Cellist, Cellistin, Organist, Organistin, Jazzmusiker,
    Jazzmusikerin, Songwriter, Arrangeur, Kapellmeister, Liedermacher, Schlagersänger,
    Schlagersängerin, Instrumentalist, Instrumentalistin, Chorleiter, Bandleader, Trompeter,
    Klarinettist, Saxophonist, Gitarrist, Gitarristin, Kabarettist, Kabarettistin,
    Librettist, Textdichter, Liedtexter.

  The list lives in one constant in code. Changing it means a new snapshot.
- **Kept per record:** `gnd`, `name` (preferredName), `variants`, `birth`, `death` (as in
  `clients.gnd_profile`), `types`, `occupations` (labels).
- **Runtime:** about 15 minutes, far below the job limit. A full refresh replaces the file.
  The pool is defined by a query, not by our persons, so nothing is "due".

## The rule (build stage B2, new step "gnd by name")

The step runs after "kinds" and before "profiles". It reads the snapshot path given to the
build (`--gnd-persons PATH`, like `--works`). Without a snapshot the step is skipped, with a
log line, and the build goes on.

**Who is matched:** rows with `kind = 'person'`, `gnd is null` and `wikidata is null`.

**Name key**, for our name and every GND name (preferred and variants):
- Our name:
  - Drop a Discogs suffix such as " (2)".
  - "Surname, Given" stays as it is. Otherwise the last word is the surname and the words
    before it are the given names ("Ludwig van Beethoven" → "Beethoven, Ludwig van").
- No key for our name when:
  - it is one word;
  - the given names are only initials;
  - it holds a separator of several persons: " and ", " & ", " und ", " - ", " / ", or more
    than one comma.
- GND names: the first two comma parts ("Kreuder, Peter, Sr." → "Kreuder, Peter").
- Both sides: case-folded, diacritics removed, whitespace and periods normalised.

**Candidates:** the snapshot records with a name key equal to ours.

**Fit,** with `y0` = the earliest `year_from` of the person's credits:
- The candidate needs a birth year, and `birth + 15 <= y0`.
- If the person has a credit with a performing role (`catalogue.roles.PERFORMING`: vocal,
  instrumental, conductor, ensemble, accompanist, performer), a known death year must be
  `>= y0 - 1`. A performer is alive at the earliest record.
- A person without any credit year is not matched.

**Link** when exactly one candidate fits **and no other candidate is left open**:
- A namesake without a birth year blocks the link. Its dates cannot rule it out.
- A namesake ruled out only by the "alive at the earliest record" rule also blocks it.
  Example: "Hugo Wolf", 1927, composer and performer, would otherwise go to a violinist
  instead of the composer who died in 1903.
- In the spike this drops 5 of the 121 links: Frank Luther (2), Albert Müller, Horst
  Hoffmann, Sam Lewis (5) and Hugo Wolf.

An exceptions file `catalogue/data/gnd_by_name_exceptions.csv` (columns `person`, `gnd`,
`reason`) lists links the owner rejects. `person` is the Discogs, BnF or SBN ID in the form
`discogs:409830`, because person row IDs are not stable before #199. A listed pair is never
linked.

When exactly one candidate fits Then the row gets `gnd`. If another row already
holds that GND, or several matched rows get the same GND, the rows are merged with the merge
path of #62 (`_Persons.merge` in `rebuild/stage_b_persons.py`). The kept row is the one that
held the GND before; otherwise the one with the most credits. Credits move with the merge.

Owner decision (2026-12-22): merge also when the two rows carry **different Discogs, BnF or
SBN IDs**, unlike #62. The shared GND ID is the evidence. In the spike, 68 of the 121 links
point to a GND that another row already holds, and 39 of those carry a different Discogs ID.
These are Discogs duplicates of one person: Henry Burr 409830 / 3068291, Vernon Dalhart,
Sergei Rachmaninoff, Jo Stafford. The kept row keeps its own scalar IDs. The other row's
differing ID is dropped from the row, and its credits move. Each such merge is counted
(`gnd_by_name_merged_id_differs`) and listed in the report.

**Dates and Wikidata:** the step runs after the Wikidata step of B2. So:
- A linked row with no `birth_text` / `death_text` takes the snapshot's birth and death
  (`name_source` unchanged). The website shows these today.
- Right after the link, the step applies the stored `wikidata-by-gnd` items of the new GND
  IDs, with the same apply code as the Wikidata step. In the first build these are usually
  missing. After the next `fetch-authorities` run they set `wikidata` and fill IDs and
  dates, and they merge as in the Wikidata step.
- The profile step (#116) runs afterwards and picks up `gnd-profiles` once they are fetched.

**Name:** a matched row shows the GND preferred name like every other GND person, in the
display form of #192, with `name_source = 'gnd'`. The name comes from the snapshot.

**Counts** in the B2 counts:
- per outcome: `gnd_by_name_linked`, `_merged`, `_several`, `_no_dates`, `_dates_misfit`,
  `_no_candidate`;
- per kind of skipped name: `_one_word`, `_initials`, `_composite`;
- `_no_years`.

**Runtime:** an index of about 314,000 records times their variants, and about 186,000
persons. Seconds to a minute in memory. It writes only the matched rows.

## Report

`python -m catalogue.gnd_by_name report OUT_DIR --snapshot PATH`, read-only on live. Like the
#116 report, it works out the kind with `decide_kind`, because live is older than #64. It
writes:
- `links.csv`: person ID, name, Discogs ID, public credits, first and last year, roles,
  then the GND ID, preferred name, life dates and occupations of the match, and the person
  row it would merge with, if any.
- `several.csv`: the persons with several fitting candidates, each with its candidates.
- `sample.csv`: the owner's review set. The 50 links with the most credits, plus 50 random
  links (fixed seed). The owner checks it before the build (briefing: "start with the
  persons with the most credits").
- Printed counts per outcome.

## Rollout

1. Merge. There is no migration.
2. Run `fetch-gnd-persons` on staging (owner's OK), then download the snapshot locally.
3. Run the report on live. The owner checks `sample.csv` and decides whether the precision is
   acceptable. The issue's "Done when" asks for this.
4. The next build (owner's OK) links.
5. After the build:
   - Edvard Moritz has GND 1024128849.
   - The persons and public credits that gained a GND are counted on staging.
   - The next `fetch-authorities` fetches the Wikidata items and profiles of the new GND
     IDs.

## Calls made in the design (owner may object)

- **No candidate without a birth year is linked** (32 of the top 1,000). Dates are the only
  safeguard against namesakes.
- **No dead performers:** a performer must be alive at the earliest record. Posthumous
  reissues therefore stay unmatched rather than risk a wrong link.
- **Composite credits** ("Collins And Harlan") are left out. Splitting them is #266 territory.
- **Performing roles** are those of `catalogue.roles.PERFORMING`. A credit without a role
  category does not count as performing.
- **Undated or "dead only" namesakes block a link** (see the rule above).
- **Pseudonym pairs** in the GND (Grosz / Hugh Williams) count as several candidates, so
  there is no link.

## Left to the builder

- Module layout. Suggestion: `catalogue/gnd_by_name.py` holds the snapshot reading, the name
  key and the rule as pure functions, plus the report. `stage_b_persons` calls it.
  `catalogue/works/snapshot.py` shares its streaming and marker code.
- Tests:
  - unit tests of the name key (each case above) and of the fit rule;
  - an integration test of the B2 step: a link, a merge with an existing GND row, several
    candidates, and an ensemble left alone;
  - the snapshot job with a fake stream;
  - a test that the Edvard Moritz case links (name, Discogs, 1941, performer).
- Doc updates: `docs/pipeline.md` (inputs table, B2), README, `docs/operations.md`.
