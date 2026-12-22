# GND profiles and gender (#116)

## Intent

Person pages should open with facts from a reliable source (#117): occupation, life dates
with places, name variants. Today the fetch step keeps only the GND preferred name
(`gnd-names`). The name rule for persons without an authority ID (#136) needs the same data:
name variants, life dates and the GND type.

The research questions on women performers and composers (#100: R6, R7) need gender. Owner
decision (2026-12-22, comment in #116): store gender as the sources give it. That means GND
`gender` from the lobid record the step fetches anyway, plus Wikidata P21. Gender is never
derived from first names, and ensembles get none.

## Goals

- The authority store holds a GND profile per GND ID (`gnd-profiles`) and the Wikidata
  genders per item (`wikidata-genders`). Both are filled by the job `fetch-authorities`.
- Every build writes one row per person with profile facts into a new table
  `person_profile`. Each value is chosen by fixed rules and records which source it came
  from.
- A read-only report lists every case where GND and Wikidata disagree, with both values. The
  owner can check it before and after a build.

## Non-goals

- Showing anything on the website, gender included. The person-page header is #117. Whether
  the website shows gender or filters by it is a separate owner decision.
- The GND country code (`geographicAreaCode`) and nationality (Wikidata P27). Left out for
  now (owner).
- Places from Wikidata.
- Changing `person.birth_text` / `death_text` or the kind rule of #64. The GND type is stored
  and reported, but it does not yet overrule `person.kind`.
- The import path `python -m catalogue.persons`. Profiles come with the next build, as for
  #62 and #64.
- Matching persons without an authority ID to the GND (#136).

## Anti-goals

- A gender guessed from a name, or a gender on an ensemble or a placeholder.
- A lookup at lobid or Wikidata during the build or from the website. The build reads only
  the store (AGENTS.md: external data is an input).
- Hiding disagreements between the sources. Each one is in the report.

## Size, measured 2026-12-22 (read-only)

Local database: 213,382 persons, 18,065 with a GND ID, 27,357 with a Wikidata ID.

lobid sample of 10,000 of these GND IDs (persons ordered by `md5(gnd)`), asked in batches of
100 like the fetch step. Results went to a scratch file, not into the store:

- 9,953 records found:
  - 9,668 persons (types `Person` plus mostly `DifferentiatedPerson`);
  - 285 corporate bodies (183 of them `MusicalCorporateBody`);
  - 1 musical work, i.e. a person row carries a work's GND ID.
- How often each field is present:

  | Field | Present |
  |---|---:|
  | occupation | 9,268 |
  | birth date | 8,954 (2,969 year only) |
  | death date | 8,395 |
  | birth place | 5,412 |
  | death place | 5,039 |
  | name variants | 6,831 (up to 161 per record) |

- Gender of the persons: 6,432 male, 1,294 female, 1,942 `notKnown`.
- Runtime: 88 s for 10,000 IDs. A full fetch of about 20,000 GND IDs takes about
  3 minutes.

Compared with Wikidata on the same sample (`wikidata-by-gnd` from the store, and P21 asked
for the sample's items):

- Gender in both sources: 7,298. They disagree in 7 cases, and the GND is wrong in all 7,
  e.g. Roy Rogers and Carmen Cavallaro as `female`, Maro Ajemian as `male`. For 1,764 GND
  `notKnown`, Wikidata has a gender.
- Birth date in both: 8,466; the year differs in 410 (5 %). Death date in both: 7,949; the
  year differs in 103. Two of the examples checked by hand were both GND errors: John
  Brownlee died in 1969 (GND 1959), Henriette Puig-Roget in 1992 (GND 1994).

## Approaches

**Fetch.** One sensible way: two new steps in `fetch-authorities`, writing two new store
kinds. Extending `gnd-names` was rejected: every reader of it (names, duplicates) would
change, and `gnd-names` skips the GND IDs whose names our DNB records already hold.

**Into the database** (the owner chose A):

- **A. Own table `person_profile`**, filled by a new step at the end of stage B2. It keeps
  the authority facts apart from the dates of our source records, and `person`, which almost
  every query reads, stays narrow. #117 joins one row.
- B. New columns on `person`. Rejected: two birth values side by side (`birth_text` and the
  profile), and a wider hot table for about 10 % of its rows.
- C. Raw profile as JSON, rules applied in the website. Rejected: data rules would sit in
  web code instead of in the build.

## Fetch steps (`catalogue/authorities/fetch.py`)

A draft exists in the working tree of `feature/gnd-profiles-116`. The builder keeps what
matches this section.

- **`profiles`**: asks lobid for every GND ID the `names` step considers, i.e. the persons'
  GND IDs plus those in the stored Wikidata answers. Unlike `names`, it also asks for IDs
  whose name our DNB records hold. It uses the same batched search, single-record fallback,
  `gnd-failures` handling, 180-day refresh and progress logging as `names` (shared code).
- **`genders`**: asks Wikidata for P21 of the persons' QIDs and of the QIDs in the stored
  answers. It asks only for items that are humans (P31 Q5), in batches of `SPARQL_BATCH`
  with `SPARQL_PAUSE`.
- The new steps run after `names` and `labels`. `fetch_kinds` accepts `profiles` and
  `genders` (workflow, README, `docs/operations.md`).

### Store values

`gnd-profiles`: GND ID -> profile, or `null` if lobid does not know the ID:

```json
{"name": "Rogers, Roy", "types": ["DifferentiatedPerson", "Person"], "gender": "female",
 "birth": "1911-11-05", "death": "1998-07-06",
 "birth_place": {"gnd": "4016802-5", "label": "Cincinnati, Ohio"},
 "death_place": {"gnd": "...", "label": "Apple Valley, Calif."},
 "occupations": [{"gnd": "4033010-2", "label": "Sänger"}], "variants": ["Slye, Leonard"]}
```

- `types`: lobid `type` without `AuthorityResource`, sorted.
- `gender`: the fragment of the GND vocabulary (`male`, `female`, `notKnown`), and only for
  records of type `Person`.
- `birth` / `death`: the first value of `dateOfBirth` / `dateOfDeath` matching `YYYY`,
  `YYYY-MM` or `YYYY-MM-DD`. Placeholders such as `[19XX]` are dropped.
- Places: the first place with an ID.
- `occupations` and `variants`: all of them, as lobid gives them.

`wikidata-genders`: QID -> sorted list of genders. Q6581097 becomes `male`, Q6581072
`female`, any other value stays its QID (e.g. Q48270). The list is empty for items that are
not humans or have no P21.

**Runtime:** `profiles` about 3 minutes (measured above). `genders` asks about 30,000 QIDs in
about 150 queries with a 1-second pause, an estimated 5 minutes. The builder measures it
with `fetch_limit` on the first run. Both are far below half of the 6-hour limit. Repeat
runs ask only for missing or old IDs.

## Table `person_profile`

Migration `028_person_profile.sql` (schema only):

| Column | Type | Meaning |
|---|---|---|
| `person_id` | `bigint primary key references person(id) on delete cascade` | |
| `gnd_types` | `text[] not null default '{}'` | GND types of the person's GND record |
| `gender` | `text` | `male`, `female` or another Wikidata QID |
| `gender_source` | `text` | `wikidata` or `gnd` |
| `birth`, `death` | `text` | `YYYY`, `YYYY-MM` or `YYYY-MM-DD` |
| `birth_source`, `death_source` | `text` | `wikidata` or `gnd` |
| `birth_place`, `death_place` | `text` | GND label of the place |
| `birth_place_gnd`, `death_place_gnd` | `text` | GND ID of the place |
| `occupations` | `jsonb not null default '[]'` | `[{"gnd": ..., "label": ...}]` from the GND |
| `variants` | `text[] not null default '{}'` | GND name variants |

The source columns get a check on the two values. A person gets a row when at least one
value is non-empty. Placeholders get no row.

## Rules (build stage B2, new step "profiles")

The step runs after "kinds", the last step of `rebuild/stage_b_persons.run_persons`. By then
duplicates are merged, so each GND ID and QID belongs to its final row, and `person.kind`
is set.

Inputs per person row:
- G: the `gnd-profiles` value of `person.gnd`.
- W: the Wikidata item of `person.wikidata` (birth and death values from the `wikidata-by-*`
  kinds) and its `wikidata-genders` value.

The rules:

- **Placeholder**: no row.
- **Ensemble**: types, occupations and variants from G. No gender, no life dates, no
  places.
- **Person**:
  - **Gender.**
    - If W has exactly one gender, it is used (`wikidata`).
    - Otherwise, a G gender of `male` or `female` is used (`gnd`). `notKnown` counts as
      none.
    - If W has several genders and G gives one of them, G's is used. If G gives none of
      them, there is no gender, and the case goes into the report.
    - A disagreement between W and G goes into the report.
    - No gender if G's types do not include `Person` and W gives none.
  - **Life dates, per field.** Wikidata wins and the GND fills gaps (owner, 2026-12-22):
    - A Wikidata value of the form `YYYY-01-01` counts as year only (`YYYY`). The fetch
      keeps no date precision, and Wikidata stores year-precise dates as January 1.
    - If W has several values, the earliest is used, as `catalogue.wikidata` does today.
    - Same year in G and W: the more precise of the two is used. If both have a full day
      and the days differ, W wins, and the case goes into the report.
    - Different year: W wins, and the case goes into the report.
  - **Places, occupations, variants, types**: from G.

The step writes all rows at once. The build schema is new, so it deletes any rows and
inserts them again, which also makes the step safe under `--resume`. It adds counts to the
B2 counts: rows, rows with gender per source, life dates per source, conflicts per field,
and persons whose GND ID is missing from the store (`not_in_store`).

The store kinds `gnd-profiles` and `wikidata-genders` are optional for the build. A store
without them (e.g. before the first fetch) gives rows from Wikidata dates only and logs how
many were missing. The build does not stop.

## Report

`python -m catalogue.person_profiles report DIR [--store DIR]`, read-only, a few minutes at
most. It applies the same rule functions to the live persons and the store, so it works
before the build that fills the table:

- `conflicts.csv`: `person_id`, `name`, `gnd`, `wikidata`, `field` (gender, birth or death),
  GND value, Wikidata value, chosen value.
- `types.csv`: rows whose GND type disagrees with `person.kind` (`person` with a corporate
  body GND, `ensemble` with a person GND), and GND IDs of other types (works, places). These
  are input for a later refinement of the kind rule.
- Printed counts: profiles found and missing, field coverage, conflicts per field.

## Rollout

1. Merge. The migration adds the empty table to `live`.
2. Run `fetch-authorities` with `fetch_kinds=profiles genders` on staging (needs the owner's
   OK: staging must be running), then pull the store locally.
3. The report on live gives the owner the conflict list.
4. The next build (owner's OK) fills `person_profile`.

## Calls made in the design (owner may object)

- **Wikidata dates of a person** come from the B2 Wikidata rows (`wikidata_rows`), looked up
  by `person.wikidata`. `person.wikidata` is only ever set from those stored items, so no
  store change is needed.
- **Report before the build:** live shows every row as `person` until a build with the #64
  kinds step has run. So the report works out the kind itself with `decide_kind`, the same
  rule and role counts as B2.
- **Gender:** if W has several genders and G has `notKnown` or nothing, there is no gender,
  and the case goes into the report.
- **Life dates:** if both values have the same year and equal precision, W is used
  (`wikidata`).
- **Foreign key:** `person_profile.person_id` gets `on delete cascade`, like
  `search_figures` (018). The merge path of `catalogue.persons` deletes person rows in live.
- **Failures:** `names` and `profiles` share `gnd-failures`. A failure means the lobid
  record itself is broken.

## Left to the builder

- Module layout. Suggestion: `catalogue/person_profiles.py` holds the rule functions and the
  report, and `stage_b_persons` calls it, as for `person_kinds`.
- Tests:
  - unit tests of the store parsers and the rule functions (each case above);
  - an integration test of the B2 step on a small schema;
  - the existing fetch tests extended for both steps.
- Doc updates: `docs/pipeline.md` (inputs, B2), README and `docs/operations.md`.
