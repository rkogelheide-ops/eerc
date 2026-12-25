# GND type decides the ensemble kind (#287)

## Goal

A person row whose GND record is a corporate body (an orchestra, a vocal group, a band) gets
kind `ensemble`, whatever its name and credits say. Today the kind rule of #64
(`catalogue/person_kinds.py`, design `2026-12-22-person-kinds-design.md`) decides by name,
life dates and role share only, so the Berliner Philharmoniker (GND 2173862-2), the Wiener
Philharmoniker, the Andrews Sisters and the Comedian Harmonists have person pages, are typed
`Person` in JSON-LD and lack the "Ensemble" tag in search. The #64 design already foresaw
that the GND type can overrule the name rule.

## Counts (local build 19, 2026-12-25)

Kinds: 189,150 person, 20,769 ensemble, 8 placeholder. `person_profile` has 26,339 rows,
18,056 of them with GND types. Kind against GND type, rows with types only:

| kind | GND types | rows |
|---|---|---:|
| person | Person | 17,564 |
| person | CorporateBody, MusicalCorporateBody | 175 |
| person | CorporateBody | 114 |
| person | CorporateBody + other | 6 |
| person | Family | 2 |
| person | MusicalWork, Work | 1 |
| person | PlaceOrGeographicName, TerritorialCorporateBodyOrAdministrativeUnit | 1 |
| ensemble | CorporateBody, MusicalCorporateBody | 151 |
| ensemble | CorporateBody (+ other) | 41 |
| ensemble | ConferenceOrEvent, SeriesOfConferenceOrEvent | 1 |

The numbers equal the issue's count on build 17. No ensemble has GND type `Person`.

The 297 rows with `CorporateBody` or `Family` (295 corporate bodies, 2 families; the rule
as decided changes the 295) carry 47,174 credits
(37,470 performer, 4,531 ensemble, 2,511 vocal, 1,144 composer, the rest other roles), are
the composer of 30 works and the target of 23 redirects. All 297 have a Wikidata ID. The
largest: Berliner Philharmoniker (4,450 credits), Wiener Philharmoniker (3,048), The Andrews
Sisters (2,574), Guy Lombardo and His Royal Canadians (2,180), The Ink Spots (1,291),
Concertgebouworkest (1,277). Four of them have life dates from Wikidata or the GND (De
Castro Sisters 1922-2010, Kilima Hawaiians, The Peanuts, Niederlande. Marinierskapel), which
today's rule reads as "a person".

The six "CorporateBody + other" rows: Garde Républicaine, Niederlande. Marinierskapel (both
OrganOfCorporateBody, military bands), Brasilien. Ministério das Relações Exteriores
(OrganOfCorporateBody), Chipmunks (FictiveCorporateBody), Escolanía de Montserrat
(Musical + ReligiousCorporateBody), Metro Goldwyn Mayer (Company).

The two Family rows: Brüder Grimm (GND 1083009273; 59 composer, 32 other, 32 performer
credits, i.e. the authors of tales set or read on record) and "Metz, Familie" (GND
138360561; 2 composer credits). Neither performs as a group.

Of the 119 corporate bodies without `MusicalCorporateBody`, 10 have no playing credit at all:
The British Council (25 credits), Brasilien. Ministério das Relações Exteriores, Metro Goldwyn
Mayer, Universidad de Antioquia, and six bare surnames with composer credits only
(Bernstein, McCoy, McCarthy, Milton, Lorenzo, Pillar), whose GND IDs point at bands or firms
of that name. The surnames look like wrong links of the kind #267 covers; the kind rule does
not repair them, it only labels them as what their GND record says.

Odd cases the rule leaves alone: Asti (person, GND 4079856-2, a place), The Skye boat song
(person, GND 1237844894, a musical work), Bachwoche Ansbach (ensemble, GND 2064720-7, a
festival). `TerritorialCorporateBodyOrAdministrativeUnit` is not `CorporateBody`, so Asti
stays outside the rule.

## Approach

The rule, in this order: (1) placeholder; (2) **new:** `ensemble` when the row's GND types
include `CorporateBody` (`Family` does not count, see the decisions below); (3) person by life
dates; (4) ensemble by name or roles; (5) person. The GND step comes before life dates
because the dates of the four groups above are founding and dissolution dates.

The kinds step stays where it is in B2 (duplicates, name links, kinds, GND by name,
profiles). Moving it after profiles does not work: `person_profiles.collect` needs the kind
(ensembles get no gender, dates or places) and `link_gnd_by_name` selects only
`kind = 'person'`. Instead the kinds step reads the GND types itself from the authority
store's `gnd-profiles`, the same entries the profiles step reads, so both see the same types
and no service is asked:

- `catalogue/person_kinds.py`: `decide_kind(person, credits, ensemble_credits, placeholders,
  gnd_types=())` gets the new step with reason `gnd_type`; a constant
  `ENSEMBLE_GND_TYPES = {"CorporateBody"}`; `gnd_types(store, person)` reads the types.
  `write_report` takes an optional store (`report --store DIR`) so the owner's report shows
  the same kinds as the build. About 10 lines.
- `rebuild/stage_b_persons.py`: `set_kinds(conn, placeholders=None, store=None)` looks up
  `store.get("gnd-profiles", p["gnd"])` for rows with a GND ID and passes the types;
  `run_persons` passes its open store. About 6 lines. The step reads one dict per row; its
  runtime stays in seconds.
- `catalogue/person_profiles.py`: `write_report` passes the types to `decide_kind`, so
  `types.csv` afterwards lists only the odd cases and the two families. `type_problem` stays as it is.

Rows that `link_gnd_by_name` gives a GND ID after the kinds step come from the GND persons
snapshot, i.e. persons, so they need no second pass.

## Downstream effects

- **URLs and stable IDs:** none. Persons and ensembles share `/<lang>/person/<id>` and the
  `person` table; IDs, redirects (#199) and `id_gone` are untouched. The 23 redirects keep
  pointing at the same rows.
- **Web:** the page kicker says "Ensemble", search shows the "Ensemble" tag, JSON-LD says
  `MusicGroup`. Cached pages are keyed by data version, so the next build's data shows.
- **Profiles:** the 295 rows keep their GND types, occupations and variants in
  `person_profile` but lose profile birth/death (4 rows have them; none has gender or
  places). `person.birth_text`/`death_text` stay as they are and still show on the page.
- **Duplicates (#62) and name links:** both run before the kinds step and do not read the
  kind, so nothing changes there. `link_gnd_by_name` skips the 295 already (they have a GND
  ID).
- **Counts and gate:** kind counts move by 295 (ensemble about 21,064, person about 188,855).
  `figures.py` excludes placeholders only; the check questions in `catalogue/gate` match by
  name pattern, not by kind.

## Tests

- Unit (`tests/unit/catalogue/test_person_kinds.py`): CorporateBody makes an ensemble even
  with a person-like name and with life dates; Family, Person, MusicalWork,
  PlaceOrGeographicName and ConferenceOrEvent do not change the kind; a placeholder stays a
  placeholder; `gnd_types` reads the store.
- Integration (`tests/integration/catalogue/test_person_kinds_report.py`,
  `test_person_profiles_report.py`): the reports read the types from the store.
- Integration (`tests/rebuild/test_stage_b_persons.py`): `set_kinds` with a fixture store
  holding a `gnd-profiles` entry with `CorporateBody` marks the row `ensemble`, writes only
  changes on a second run; `write_profiles` then gives that row no birth or death.

## Rollout

Code lands on `main`; the next build sets the kinds (staging pipeline, or a local build with
the owner's OK, about 3 hours). Check after the build: `python -m catalogue.person_profiles
report` gives a `types.csv` with only the odd cases and the two families, and the B2 log
shows about 295 more ensembles than build 19. No migration and no backfill.

## Decided (owner, 2026-12-25)

1. **Family:** not an ensemble. Brüder Grimm and "Metz, Familie" are authors and composers,
   not performing groups; they stay persons. Only `CorporateBody` counts.
2. **Non-musical corporate bodies** (British Council, a ministry, MGM, a university) become
   "Ensemble" as well. No organisation kind.
3. **Odd cases** (Asti, The Skye boat song, Bachwoche Ansbach) stay as they are and are only
   listed here; they are linking errors more than kind errors.
4. **Bare surnames with corporate-body GND IDs** (Bernstein, McCoy, McCarthy, Milton,
   Lorenzo, Pillar) become ensembles by the rule, without a special case; the wrong links are
   listed on #267, whose subject they are.
