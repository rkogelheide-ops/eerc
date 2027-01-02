# Briefing: EERC – a linked catalogue of early recordings (working title)

Handover from a sparring session on 2026-11-29, to be continued in Claude Code.
Translated from the German original (see Git history of this file) on 2026-11-30.

> **Historical, state of 2026-11-30.** The goal (section 1) and the principles (section 3) still hold. Sources, technical frame and plan describe the start of the project and are not updated; the current state is in the README ("Documentation") and the GitHub issues.

---

## 1. Goal in one sentence

**Bring together** existing catalogues, discographies and metadata on early shellac recordings (focus on Europe, c. 1898–1939), **link** them through **label + matrix number** as the shared key, enrich them with **authority data** (GND, Wikidata, VIAF, MusicBrainz) and **link to existing digitisations**, so that for every recording you can see what is known about it and where you can listen to it.

**Guiding question for users:** *"Which recording is this, who can be heard on it, and where can I listen to it online?"*

No cataloguing of our own and no digitisations of our own. The added value lies in **linking** what already exists in scattered places.

---

## 2. Context: why this is a real gap

- For the USA there is the **Discography of American Historical Recordings (DAHR, UCSB)**, but **no European counterpart**. The field has named one as a desideratum for years.
- The European landscape is fragmented (details in section 5): the Gramophone Company at the EMI Archive Trust, Fonotipia only as an Excel file on CD-ROM (2003), the Lindström group (Odeon, Beka, Parlophon) with private collectors and societies, digitisations spread over SLUB, DNB, BnF/Gallica, Europeana, CHARM, Phonobase, Internet Archive.
- **CHARM** (King's College London / Royal Holloway) structured the Kelly, Gray and WERM data in 2004–2009 and provided about 5,000 sound files, but it is frozen and cannot be exported as a dataset.
- **Europa Discographia**: an initiative of the Early Recordings Association (ERA, University of Surrey), founded after the ERA conference 2025. 18 partners from 13 countries (among them the Phonogrammarchiv of the Austrian Academy of Sciences and King's College London Music Archives). Priorities: **metadata harmonisation, ethical data exchange, AI-assisted cataloguing**. So far **no public results or platform**. This project should connect to that initiative and could be contributed to it as a building block.

---

## 3. Principles (not negotiable)

1. **Do not publish other people's data without permission.** Where the licence is unclear: use the data internally for feasibility tests only, publish nothing, ask the source.
2. **Check the terms of use and `robots.txt` of every source** before fetching. Throttle requests (at most 1 request/s per host), User-Agent with a contact address.
3. **Never copy or host sound files.** Only link to them.
4. **Provenance for every field:** where the statement comes from, when it was fetched, under which licence.
5. **Precision before completeness:** every link gets a confidence and a reason (matching method). Uncertain matches stay candidates until they are checked.
6. **Process data with deterministic code.** An LLM only helps to split messy free-text fields, with validation and tests, and is never an unchecked source of facts. *Extended on 2027-01-02: AI may also identify works, persons and recordings, in a separate step before the build and under the rules in `docs/decisions/2027-01-02-ai-lists-as-build-input.md`.*
7. **Source criticism applies to every source** (added by the owner on 2027-01-02). Librarians, discographers, databases, rules and AI all make mistakes, each in their own way. A statement is neither trusted nor rejected because of who or what made it. EERC shows where it comes from and how it came about, measures how often such statements are wrong where that is possible, and corrects what it finds.

---

## 4. Technical frame

Build on the existing platform:
- Python service + PostgreSQL on **Azure Container Apps**, two stages (staging/prod), scale to zero with backup/restore
- E2E tests, documentation and observability exist; Keycloak planned
- Imports as scheduled **Container Apps Jobs**
- `httpx` (async), SQLAlchemy/Alembic or similar, following the existing stack

---

## 5. Sources

Status: ✅ checked, ⚠️ to be clarified, ❌ not usable without an agreement

### 5.1 Discographies / catalogues
| Source | Content | Access | Licence / status |
|---|---|---|---|
| EMI Archive Trust – Gramophone Company Discography | >430,000 recordings, from Alan Kelly's lists | website search | ⚠️ check terms of use, probably no bulk access → ask |
| DAHR (UCSB) | US labels, also European branches (e.g. Italian Columbia, Odeon Berlin via US issues); Linked Data | website, Linked Data | ⚠️ check licence/data access |
| CHARM Discography (KCL) | Kelly, Gray, WERM; searchable, not exportable | website | ⚠️ internal tests only; ask for an export (charm@kcl.ac.uk) |
| Lotz-Verlag online discographies | Lindström group: matrix blocks, Odeon, Parlophon and Vox catalogues | static HTML pages | ❌ private → only by agreement |
| GHT-BaseWEB (Gesellschaft für Historische Tonträger, Vienna) | discographic data, >19,000 digitised discs/cylinders | members | ❌ only by agreement/membership |
| Fonotipia Catalogue 1904–1939 (Beardsley, Historic Masters) | complete Fonotipia matrices | Excel on CD-ROM, commercial | ❌ |

### 5.2 Digitisations (something to listen to)
| Source | Content | Access | Licence / status |
|---|---|---|---|
| Deutsche Digitale Bibliothek (DDB) | among others SLUB "Archiv der Stimmen" (c. 8,500 discs / 17,000 recordings), DNB shellac digitisations | REST API (API key) | ✅ metadata CC0 |
| Europeana | among others results of Europeana Sounds (2014–2017) | REST API | ⚠️ metadata CC0 as far as I know, verify |
| BnF / Gallica | French shellac discs (incl. Pathé), digitisations | SRU/IIIF, data.bnf.fr | ⚠️ check metadata licence |
| CHARM Sound Files | c. 5,000 transfers (FLAC/MP3), search by matrix | website | ⚠️ ask about metadata licence; linking is unproblematic |
| Phonobase | Pathé and others, with matrix numbers and audio | website | ⚠️ ask |
| Internet Archive (Great 78 and others) | mainly US, partly European | API | ⚠️ check |

### 5.3 Authority data
| Source | Purpose | Licence |
|---|---|---|
| GND (DNB) | persons, corporate bodies, works | ✅ CC0 |
| Wikidata | bridge to all other IDs | CC0 |
| MusicBrainz | recordings/works/artists, target system for contributions | core data CC0 |
| VIAF | international person matching | check |

---

## 6. Data model (draft)

```sql
-- Label/company (Gramophone Co., Fonotipia, Pathé, Odeon, Beka, ...)
create table label (
  id bigserial primary key,
  name text not null,
  company text,                -- e.g. Carl Lindström AG
  country text,
  wikidata_id text
);

-- The recording = one matrix (+ take); central node
create table recording (
  id bigserial primary key,
  label_id bigint references label(id),
  matrix_raw text not null,     -- as in the source
  matrix_norm text not null,    -- normalised (see section 7)
  take text,
  recorded_date text,           -- allow fuzzy dates (1902-09?)
  recorded_place text,
  title text,
  work_id bigint,               -- optional, reference to a work
  unique (label_id, matrix_norm, take)
);

-- Issues/pressings: catalogue numbers, couplings, country issues
create table issue (
  id bigserial primary key,
  recording_id bigint references recording(id),
  label_id bigint references label(id),
  catalog_number text,
  side_number text,
  coupling text,
  country text
);

-- Persons and their role on the recording
create table person (
  id bigserial primary key,
  display_name text not null,
  gnd_id text, wikidata_id text, viaf_id text, musicbrainz_id text,
  birth text, death text
);
create table recording_person (
  recording_id bigint references recording(id),
  person_id bigint references person(id),
  role text                     -- performer, conductor, composer, lyricist, accompanist
);

-- Digitisations: where you can listen to it
create table digital_object (
  id bigserial primary key,
  recording_id bigint references recording(id),
  provider text,                -- SLUB, DNB, BnF, CHARM, Phonobase, ...
  url text not null,
  rights text,
  source_record_id bigint
);

-- Raw record per source (provenance, stored unchanged)
create table source_record (
  id bigserial primary key,
  source text not null,
  external_id text,
  fetched_at timestamptz not null default now(),
  license text,
  payload jsonb not null,
  unique (source, external_id)
);

-- Links with their reason
create table link (
  id bigserial primary key,
  source_record_id bigint references source_record(id),
  recording_id bigint references recording(id),
  method text,                  -- matrix_exact | matrix_fuzzy | catalog | title_performer_date | manual
  confidence numeric,           -- 0..1
  status text default 'candidate', -- candidate | confirmed | rejected
  note text
);
```

---

## 7. Core problem: normalising matrix numbers

The matrix number identifies the original recording, but it is written differently depending on label, period and source. Normalisation is **label-dependent** and the domain core of the project.

**Requirements:**
- a function `normalize_matrix(label, raw) -> MatrixKey(prefix, number, suffix, take, size_hint)` per label family
- do not discard prefixes/suffixes but keep them as separate fields (they encode size, recording location, engineer, series)
- tolerate special characters (`½`, `+`, spaces, hyphens)
- when unclear: keep the raw value, `matrix_norm` as the best attempt, flag `uncertain`

**Test cases from real sources** (label → raw values):
| Label | Raw values |
|---|---|
| Gramophone / G&T / HMV | `863 x`, `460g`, `810 B`, `3x`, `3313a`, `1630b`, `2863 R`, `1231F`, `819z`, `2181h`, `2370i`, `9338b`, `312½`, `3074F`, `Cc 20614`, `A 13104`, `Con280` |
| Fonotipia | `xPh 1855`, `xPh 2693`, `xPh 3607` (prefix: Ph = 19 cm, XPh = 27 cm, XXPh = 30 cm) |
| Odeon | `xxB 7065` |
| Pathé | `54974-GR+`, `55619-GR`, `53105GR+2`, `53067-GR`, `30012-WG`, `64053-RA+` |
| Zonophone | `6143o`, `X-1773` |
| Deutsche Grammophon | `1092x`, `1424bm`, `1427½bm` |
| Columbia | `W142748`, `WAX 3962` |
| HMV (CHARM spelling) | `CA_18560-1` (matrix + take) |

The meaning of each suffix has to be researched and documented per label (DAHR glossary, CHARM introduction, Lotz matrix blocks as reference; do not copy, use only as knowledge).

---

## 8. Matching strategy (in order)

1. **Exact:** label + normalised matrix (+ take)
2. **Catalogue number:** label + catalogue/side number when the matrix is missing
3. **Fuzzy:** title + performer + year + label (normalised strings, similarity measure), always only as a candidate
4. **Persons:** through GND/Wikidata, not through names alone (pseudonyms, name changes, homonyms)

Every link stores method and confidence. Candidates are confirmed or rejected in a simple review view.

---

## 9. Phases

### Phase 0: feasibility check (first; decides everything else)
- apply for a DDB API key; fetch shellac records of SLUB and DNB (sample ~500)
- **Check: are label, matrix and catalogue numbers in the metadata, and how clean are they?** (field analysis, share of filled fields)
- the same for Europeana and Gallica (samples)
- review the terms of use of all sources from section 5 and document them in `docs/sources.md`
- **Result:** short report with coverage per source and go/no-go for matrix-based matching

### Phase 1: normalisation
- `normalize_matrix` for Gramophone/G&T, Fonotipia, Pathé
- test suite with all cases from section 7
- log unknown patterns instead of discarding them

### Phase 2: import of open sources
- load DDB (CC0) and possibly Europeana into `source_record`
- create `recording`, `issue`, `person`, `digital_object` from them
- authority data: take GND IDs where present; match with Wikidata

### Phase 3: linking and internal comparisons
- merge duplicates across sources (same matrix, several digitisations)
- **Internal and unpublished:** matching tests against CHARM/EMI/DAHR samples to measure hit rates
- review view for candidates

### Phase 4: interface
- search by label + matrix, catalogue number, person, title
- detail page per recording: all known statements with their origin, all listenable copies as links, authority IDs
- server-rendered, indexable (schema.org `MusicRecording`)

### Phase 5: connecting outwards
- export (CSV/JSON-LD), open data only from sources with a clarified licence
- contributions to Wikidata/MusicBrainz where useful
- results as an offer for talks with CHARM/KCL and Europa Discographia (ERA)

---

## 10. Side application: LexM (marginal only)

The same infrastructure can find shellac recordings of the persons listed in the *Lexikon verfolgter Musiker und Musikerinnen der NS-Zeit* (LexM, Universität Hamburg / Akademie der Wissenschaften in Hamburg). Approach later: pilot with 50–100 persons, matching only through name + life dates + GND (no article texts taken over), result as an **unpublished list** for the project management. Check beforehand whether LexM articles already list sound carriers. **Not part of the first phases.**

---

## 11. Open questions

- How well are matrix numbers recorded in DDB/SLUB/DNB metadata? (Phase 0)
- Licences of Europeana, BnF, DAHR, Phonobase, Internet Archive, CHARM metadata
- Does Europa Discographia already have a data model or standards to follow? (ask ERA: earlyrecordingsassociation@surrey.ac.uk)
- Which work identification (GND work, Wikidata, MusicBrainz work) becomes primary?

---

## 12. References

- DAHR: https://adp.library.ucsb.edu
- EMI Archive Trust – Gramophone Company Discography: https://www.emiarchivetrust.org/collection/discography/
- CHARM Discography: https://charm.kcl.ac.uk/discography/disco.html
- CHARM Sound Files: https://charm.kcl.ac.uk/sound/sound.html
- Europa Discographia (ERA): https://www.surrey.ac.uk/early-recordings-association/workgroups/europa-discographia
- Deutsche Digitale Bibliothek API: https://api.deutsche-digitale-bibliothek.de
- Phonobase: https://phonobase.org
- Lotz-Verlag online discographies (reference only): https://www.lotz-verlag.de
- GHT – Gesellschaft für Historische Tonträger: https://phonomuseum.at
