# EERC: normalising credits into persons and roles

Status: design approved by the owner on 2026-12-01, implemented on the branch, local dress rehearsal done (2026-12-02). Branch:
`feature/eerc-person-normalization` (from `main` at 173c2d5; PR #18 is still open
and also touches `messages.po`, see "Constraints").

## Why

EERC exists to show, on one page, what every source says about a recording. For
performers that promise breaks on DNB data. Recording 3094 (Puccini, "O du
süßestes Mädchen", Gigli/Caniglia) lists about 20 "Performer" lines for six
people: "Beniamino Gigli, tenor. Maria Caniglia, soprano", "Giacosa & Illica,
Puccini", "In Italian w. orch.", "Sopr. u.Ten. in ital. m. Orch.", and so on.
The owner decided this is the gap the platform is meant to fill, so the lines are
normalised, not hidden.

Target for that page (agreed): each person once, in the style the page already
uses for Gigli and Caniglia, sorted into Performers or Composer / text:

```
PERFORMERS
Gigli, Beniamino     Tenor · slub, bnf, discogs, dnb        GND · Wikidata · …
Caniglia, Maria      Soprano · slub, discogs, dnb           GND · Wikidata · …
Goehr, Walter        Conductor · discogs, dnb               GND · Wikidata · …

COMPOSER / TEXT
Puccini, Giacomo     Composition · slub, discogs, dnb       GND · Wikidata · …
Giacosa, Giuseppe    Lyrics · dnb                           GND · Wikidata · …
Illica, Luigi        Lyrics · dnb                           GND · Wikidata · …
```

## Current state (measured on the local full import, 2026-12-01)

| Source | Credits | linked to a person | with a role |
|---|---|---|---|
| BnF | 116,966 | 100 % | 100 % (MARC relator codes, e.g. `721`) |
| Discogs | 2,874,539 | 99.2 % | 57.1 % (track main artists carry no role) |
| SLUB | 52,757 | 88.9 % (rest: ensembles, no corporate-body model) | 99.7 % |
| DNB | 810,511 | 0 % | 0 % |

- `catalogue/importers/dnb.py` `_persons` turns every MARC 245 $c string
  (statement of responsibility, names the *authors*: "Puccini - Giacosa - Illica")
  and every 500 $a note not filtered by `NOT_PERFORMER` into one `PersonCredit`
  with no role and no authority hints. The web shows each as "Performer".
- 500 notes mix persons, roles, ensembles and attributes of the recording in many
  languages: "Tenore comm. Aureliano Pertile", "Chanté par Victor Verteneuil, 1er
  ténor du Théâtre Royal de la Monnaie de Bruxelles, avec accompagnement
  d'orchestre symphonique", "Gré Brouwenstijn (sopr.). The Radio Philharmonic
  Orchestra (Hilversum). Cond.: Paul van Kempen", "Sung in Italian", "Sopr. u.Ten.
  in ital. m. Orch.".
- 263,516 recordings have DNB statements; 39,614 of them also have person-linked
  credits from SLUB/BnF/Discogs, 223,902 rely on DNB text alone.
- Discogs has about 23k unlinked free-text author credits ("Glazer - Alstone",
  role "Written By"), the same shape as DNB 245 $c.
- Role mapping runs in the website only: `catalogue/web/roles.py` maps raw roles
  to ten categories at render time. The owner's requirement (data model v2) is
  that this belongs in the data layer.
- Persons are created only from authority IDs and credits linked only by
  authority hints (`catalogue/persons.py`). Re-derived records lose their links;
  every import ends with `create_persons_from_hints` + `resolve_credits`.
- The import re-derives a record only when its payload hash changes, so a change
  to `derive()` does not reach existing data on its own.

All six people on recording 3094 already exist as persons with GND and Wikidata
IDs. Gigli, Caniglia, Puccini and Goehr are already linked to that recording by
other sources; Giacosa (GND 118717251) and Illica (GND 119533219) are not.

## Goals

1. DNB lines are parsed into credits: one row per name, with a role, the source
   line kept for traceability.
2. Roles are normalised at import time for **all** sources and stored in the
   database; the website reads them instead of mapping them.
3. Parsed credits are linked to persons that already have an identity (any
   `person` row), using the rule below. Nothing new is created.
4. The recording page shows each person once, with one normalised role label,
   grouped into Performers and Composer / text (the person page and search
   follow automatically from the stored data).
5. A command re-derives the credits of a source from stored payloads, without a
   new harvest, without touching mention or recording IDs.

## Non-goals (later, separate topics)

- Person duplicates (same human under two person rows, e.g. Discogs "Willy" and
  "Willi Breuer", or two GND rows for Zenatello): finding and confirming merges.

- Creating new persons from DNB names (GND lookup, AI, candidates with status and
  provenance). This builds on this work; it is "approach B" from the
  conversation and was explicitly deferred.
- Recording attributes in the notes (sung language, "with orchestra", "sung in
  original key"). Dropped from the person list; they stay in the raw payload. The
  owner wants to discuss them with title and work: e.g. recording 3094's title is
  German ("O du süßestes Mädchen") while it is sung in Italian, so the note is
  closer to the title than to the persons.
- Ensembles and corporate bodies as their own entity. Ensembles are parsed as
  credits with role category `ensemble` and stay unlinked.
- Discogs pseudo-persons ("Orchestra Conducted By Walter Goehr", person 185669;
  "Unknown Artist").
- The "Year 1900" derivation bug on recording 3094.
- Search UI changes. Composer search on equal footing (v2 requirement) gets
  better data from this work but no new UI here.

## Anti-goals (would make this a failure even if it works)

- **Wrong links.** Linking a DNB name to the wrong person is worse than not
  linking it. Every rule chooses precision over recall; ambiguous means unlinked.
- **Losing information.** No source text may disappear without trace: every
  credit keeps the line it came from, and the payload stays untouched.
- **Silently dropping people.** A line the parser cannot read must not vanish
  from the page just because it is not a clean "name, role" pair.

## Approaches considered

1. **Parse in the importer (chosen).** `derive()` emits parsed credits; role
   normalisation moves into the import layer for all sources; a linking step in
   `catalogue/persons.py` applies the name rule; a re-derive command applies it
   to existing data. Logic sits in the data layer, as the owner requires, and
   every future import is correct by itself.
2. **Post-processing run.** Import unchanged; a separate run reads the raw rows
   and writes parsed credits to a second table. Rejected: two sources of truth
   for credits, every query must know which one counts, and an extra step that
   can be forgotten.
3. **AI parsing.** Belongs with creating new persons (deferred), not with the
   deterministic first step.

## Design

### Data model (new migration)

On `mention_person`:

- `role_category text` – one of the existing categories (`vocal`,
  `instrumental`, `conductor`, `ensemble`, `accompanist`, `performer`, `composer`,
  `lyricist`, `arranger`, `other`) plus a new `author` (composer or lyricist, not
  yet known which). Filled for every source at import.
- `role_term text` – normalised, finer role from a controlled vocabulary used for
  display, e.g. `tenor`, `soprano`, `baritone`, `piano`, `violin`, `conductor`,
  `composer`, `lyricist`. Null when only the category is known.
- `source_text text` – the raw line the credit was parsed from (DNB 245 $c / 500
  $a, Discogs free-text author string). Null where the source gave a structured
  credit.
- `link_method text` – how `person_id` was set: `authority` (hint, existing
  behaviour), `recording_context`, `unique_name`. Null when unlinked.

`role` keeps the role exactly as given; `name_as_credited` holds the parsed name
form ("Beniamino Gigli", "W. Goehr"). Both stay as they are for structured
sources.

### Role normalisation

`catalogue/web/roles.py` moves to `catalogue/roles.py` (mapping only). It gains
`role_term` mapping and DNB vocabulary in the languages seen (de, en, it, fr, nl:
"tenore", "ténor", "sopr.", "Dir.", "cond. by", "diretti dal M.o", ...). The
importers' shared flow fills `role_category` / `role_term` when inserting
credits. Translated labels for categories and terms stay in the web layer.

### DNB parser

- **245 $c** names authors. Split on the separators seen ("-", "&", "and",
  "u.", ","), strip prefixes such as "musique de", "paroles de", "words by" and
  use them as role hints where present ("paroles de" → lyricist). Without a hint
  the credit gets category `author`.
- **500 $a** notes are split into segments (sentence and list separators, while
  keeping abbreviations like "Sopr." and "M.o" intact). Each segment is
  classified as:
  - *person with role* ("Beniamino Gigli, tenor", "Tenore Giovanni Zenatello",
    "Cond.: Paul van Kempen") → one credit;
  - *ensemble* ("The Radio Philharmonic Orchestra (Hilversum)", "Band of H. M.
    Life Guards") → credit with category `ensemble`;
  - *attribute* (language, accompaniment, key) → no credit;
  - *unreadable* → one credit with the whole segment as `name_as_credited`,
    category `performer`, so nothing vanishes (anti-goal 3). These show as today.
- Accompaniment phrases ("with orchestra", "m. Orch.", "con orch.") are
  attributes, not ensemble credits; an ensemble credit needs a named ensemble.
- *Builder's call, set here:* the `NOT_PERFORMER` and `YEAR` filters apply per
  segment, not per whole note, so "Gré Brouwenstijn (sopr.) … recorded 1951" keeps
  the person (anti-goal 3).

### Linking rule (runs after `resolve_credits`)

Name matching compares normalised forms (case, accents, "Surname, Given" vs
"Given Surname", initials). The variants a person is known under are
`person.name` plus every `name_as_credited` already linked to that person by
authority (this is how "Benjamino Gigli" matches via Discogs).

1. **Recording context:** candidates are persons already linked (by authority)
   to any mention of the same recording. A name matches if the surname matches
   and the given name or initial does not contradict. One candidate →
   `link_method = 'recording_context'`. Two or more → no context link; the
   credit falls through to step 2. That is safe: every candidate that fits in
   the context is also a person of the catalogue and competes in step 2, so
   step 2 cannot pick one of them alone either.
   *Call, set here:* a candidate must also fit the parsed role category: a
   conductor or singer credit never matches a person linked there only as
   `ensemble` (this keeps Discogs pseudo-person 185669 "Orchestra Conducted By
   Walter Goehr" from blocking Walter Goehr). Persons whose name contains
   ensemble words or equals "Unknown Artist" are never name-match candidates.
   *Owner's decision:* mentions with link status `candidate` count as the same
   recording too (about 143k DNB mentions with an uncertain matrix reading, next
   to about 166k `confirmed`); only `rejected` ones are excluded. Reason: if the
   grouping is wrong the recording is misplaced, but a name and role that match a
   person there still almost certainly mean that person.
2. **Unique name, whole catalogue:** for names still unlinked. A full name
   (given name or initial + surname) must match exactly one person. A surname
   alone is accepted only for 245 $c author names, when exactly one person with
   that surname has composer/lyricist credits elsewhere. →
   `link_method = 'unique_name'`.
   *Owner's decisions (sample review, 2026-12-01):*
   - **Given name beats surname-only (V1).** When the credit gives a given name
     or initial, a person whose known variants carry no given name at all does
     not count as a competitor, provided exactly one person's given name
     positively agrees. "Max Kuttner" links to Kuttner, Max (GND 134437470)
     although a Discogs-only "Kuttner" (boogie-woogie title) exists; "Willy
     Breuer, Köln" links to Discogs "Willy Breuer" by the exact spelling
     ("Willi Breuer" is a different spelling and does not compete).
   - **Surname only needs an identity (V2).** A surname-only credit links only
     if exactly one compatible person exists *and* that person has a GND or
     Wikidata ID. Persons without such an ID still count as competitors. So
     "von Ullmann" (only a Discogs "W. O. Ullmann") and "Lehar" (Franz Lehár
     plus Discogs-only "Lehar" and "Louis Lehar") stay unlinked. Title and
     frequency signals (Lehár) belong to the work level and to approach B.
3. Otherwise unlinked; the parsed name and role stay.

For `author` credits that get linked, the category becomes `composer` or
`lyricist` from the person's majority category among their other credits.

The same rule runs for the Discogs free-text author credits. *Call, set here:*
on the Discogs side this branch only splits credits that have no authority hint
and a free-text author string (about 23k); the re-derive for Discogs is limited
to the source records holding such credits, not all 2.87M credits.

*Call, set here – when links are recomputed:* name-based links
(`recording_context`, `unique_name`) are never sticky. After an import the
linking step clears and re-evaluates them for the recordings the import
affected (the set `run_import` already collects for relinking); the re-derive
command re-evaluates all of them. A link that has become ambiguous is removed.
Authority links are untouched.

### Display names from the authority files (added 2026-12-01, owner's decision)

`person.name` is today the first spelling the import happened to see. 2,942 of
26,286 persons with a GND or Wikidata ID show only a surname, e.g. person 19574
"Breuer" is Franz Josef Breuer (GND 120553686), credited as "Josef Breuer",
"F. J. Breuer", "Breuer". On the new per-person list this is visible at once.

- Persons with a GND take the GND preferred name ("Breuer, Franz Josef").
  Persons without a GND name take the Wikidata label (de, else en).
- Sources, in this order (changed 2026-12-02 after the per-ID run proved too
  slow: about 36 names a minute, 10 hours for 26,286 persons):
  1. Our own DNB records: MARC person fields 100/600/700 with
     `$0 (DE-588)<gnd>` carry the GND preferred form. Name = `$a`, then
     ` $b`, then `, $c` for each `$c` ("Friedrich II., Preußen, König"),
     without the non-sorting marks U+0098/U+009C, NFC-composed (the DNB
     records hold decomposed letters). Several spellings for one GND: the
     most frequent wins. Measured 2026-12-02 on the full import: only 80
     such fields in 327,766 records (29 GND IDs, 17 of them persons); all 29
     identical to lobid's `preferredName`. Most GND IDs of our persons come
     from Wikidata and SLUB, not from DNB person fields.
  2. The remaining GND IDs from lobid-gnd, 100 IDs per search request
     (`https://lobid.org/gnd/search?q=gndIdentifier:("…" OR …)&format=json&size=100`;
     lobid answers HTTP 500 for `size` > 100), and one by one
     (`https://lobid.org/gnd/<id>.json`) only for IDs the search does not
     return (e.g. redirected records). An ID that keeps answering 500 is
     skipped and asked again on the next run.
  3. Wikidata labels in SPARQL batches of 200 items
     (`rdfs:label` de/en), only for persons without a GND name.
- Each lobid answer is cached as `gnd-<id>.json`, each SPARQL batch as
  `labels-<sha1>.json`, in its own pipeline step `person-names` (Blob folder
  `person-names/` of the Wikidata cache container). No transaction stays
  open while the services are asked; the names are written in one short
  transaction at the end.
- Local run on the full import, 2026-12-02 (5,051 lobid answers already
  cached): 17 names from DNB records, 17,078 from lobid, 8,473 from Wikidata,
  718 persons without a name; 15,233 changed, 10,335 unchanged. About 30 min
  in all, most of it file access on the Docker Desktop bind mount and
  retries; 49 GND IDs answer HTTP 500 at lobid both in the search and one by
  one (some are not GND IDs at all, e.g. "Alt116957468").
- The old name is not lost: it stays as `name_as_credited` on the credits, which
  remain variants for name matching.
- Persons without any authority ID keep their name.
- Person duplicates (Discogs "Willy"/"Willi Breuer", two GND rows for Zenatello)
  are **not** part of this: merging needs confirmation and is its own topic.
- Display order (owner's decision 2026-12-02): `person.name` keeps the GND
  form as stored ("Cleva, Fausto"), which suits sorting and lists. The website
  shows a GND name in direct order when it has exactly one comma with text on
  both sides: "Cleva, Fausto" → "Fausto Cleva", particles as GND gives them
  ("Beethoven, Ludwig van" → "Ludwig van Beethoven"). Names with several
  commas ("Friedrich II., Preußen, König") or none stay as they are.
  Only GND names are turned around (fix after the final review): the person-names
  job records where a name came from in `person.name_source` (migration 008:
  'gnd' or 'wikidata', also where the name was already right); other names
  (Wikidata labels, names from Discogs or BnF credits such as "Joe Mares, Jr."
  or "Orchester des Deutschen Opernhauses, Berlin") keep their comma. Even a
  GND name is not turned around when a suffix (Jr., Sr., II) or an ensemble
  word follows the comma. Until person-names has run after migration 008,
  `name_source` is null and every name shows as stored.
  `catalogue.web.names.display_name` (also the Jinja filter `display_name`)
  does this on recording, entry, person and search pages, page titles,
  performer lists and JSON-LD. Names as credited by the sources are never
  turned around, and the citation keeps the composer's surname only.

### Re-derive command

`python -m catalogue.rederive_credits <source>` (name is the builder's call):
for every live source record of the source, run `derive()` on the stored payload
and replace the `mention_person` rows of its mentions. Mention, recording and
source-record IDs stay unchanged; link decisions are untouched. Then
`create_persons_from_hints`, `resolve_credits`, the new linking step and
`refresh_figures`. Holds the pipeline lock. Also usable after any future parser
change.

### Website

- `load_statements` and the person page read `role_category` / `role_term`
  from the database; `roles.py` is no longer imported by the web for mapping.
- `_credit_entries` (`catalogue/web/views.py`) shows normalised labels per
  person instead of the list of raw roles. *Call, set here:* the distinct
  `role_term` labels, most specific first; a generic label (Performer, Vocal) is
  dropped when a specific one exists for that person. Real disagreements stay
  visible ("Tenor, Baritone"), because showing what every source says is the
  point of the site. The raw roles and source lines are available as a tooltip
  (`title` attribute).
- Unlinked entries still merge on the parsed name (case- and accent-insensitive)
  instead of the raw line.
- "dnb" appears in the person's source list like any other source.
- Unreadable segments appear as unlinked entries, as today.
- `author` credits appear under Composer / text with the label "Composer / text".

## Acceptance

- A hand-labelled sample of DNB lines (about 200 lines: random plus the recording
  3094 lines, stored as test fixtures) with expected names, roles and links.
  Claude labels it and checks every expected link against GND/Wikidata; the
  owner reviews the ~30 hardest cases (owner's decision). It includes
  "Walter Goehr mit Orchester" (Goehr linked, "mit Orchester" dropped) and
  "Orchestra conducted by Walter Goehr" (unnamed orchestra dropped, Goehr as
  conductor), with Discogs pseudo-person 185669 present in the test data.
- **Precision of links on the sample: no wrong link.** Recall and the share of
  "unreadable" segments are measured and reported, not targeted.
- On the full local import, report: share of DNB credits linked per method,
  share of DNB-only recordings with at least one linked person, runtime of the
  re-derive.
- Recording 3094 looks like the target above.

## Constraints

- PR #18 (`feature/eerc-frontend-polish`) is open and changes
  `catalogue/web/translations/de/LC_MESSAGES/messages.po`. New UI strings
  (role term labels) are added only after #18 is merged, by rebasing this branch
  on `main`; before that, work on data layer and parser.
- The local database holds a full import; the re-derive runs on it, never a drop
  of the volume.
- Running the re-derive on Azure staging costs money and needs the owner's OK; it
  is not part of this branch's done criteria.
- Project language English; tests: unit (parser, name matching), integration
  (re-derive, linking), browser (recording page).

## Calls left to the builder

- Exact controlled vocabulary for `role_term` and its translated labels.
- Parser internals (regex vs small tokenizer), as long as the sample passes.
- Name and CLI shape of the re-derive command; batching for 811k credits.
- Where the person-variant index lives (query vs temporary table).
- Index changes needed by the linking queries.
