# Shellac catalogue: data model (first version)

Date: 2026-11-30. Status: draft for approval.
Context: `docs/BRIEFING_schellack-katalog.md` (goal, principles, first model draft),
`docs/schellack-phase0-report.md` (sources and measurements),
`docs/superpowers/specs/2026-11-29-schellack-frontend-design.md` (views; section 6
lists what the frontend needs from the model).

## 1. Intent

The catalogue links what open sources say about early shellac recordings, using the
normalised matrix number as the shared key (`schellack/matrix.py`). The first
version should create value quickly: find a recording by matrix, title, catalogue
number or person, and see on one page what every source says about it, where a copy
survives and where it can be heard. The model starts small and grows with the
frontend; later parts (works, recording sets) are added as new tables without
rebuilding the existing ones.

## 2. Goals, non-goals, anti-goals

Goals:
- Supports the first frontend version: search, recording detail page, person page.
- Keeps every statement tied to the source that made it (briefing principle 4).
- Distinguishes **holdings** (a library owns a copy) from **documentation**
  (a discography says the disc exists or existed).
- New sources and repeated runs of existing sources are integrated by the same
  import flow, without schema changes.

Non-goals for this version:
- Works with parts, recording ↔ work links, arrangements, timelines.
- Recording sets (several sides that belong together).
- Pseudonyms and name variants as their own structure; ensemble/corporate-body type.
- Public review view (waits for Keycloak, see frontend design 5.3).

Anti-goals (failure even if it works technically):
- A re-import overwrites a confirmed or rejected link that was decided by hand.
- An unconfirmed link is shown as a fact.
- A public ID that someone may have cited stops resolving.
- Data from a source whose licence is not cleared appears on a public page.
- Something is deleted because a source dropped it.

## 3. Constraints

- Scope: **all shellac discs, no period cut** (owner's decision 2026-11-29). Period
  filters belong to the views. Many records have no year.
- Stack: PostgreSQL, psycopg without ORM, Flask. The repo has no migration tool yet.
- Own database for the catalogue (frontend design section 7), separate from the
  favourites app; same Postgres server locally (compose), Azure later.
- Data volumes at the start (harvested 2026-11-29/30, in `D:\schellack-daten\`):
  DNB 327,766 records (323,392 music recordings, 292,122 with matrix), Discogs
  481,014 shellac releases (322,420 with matrix values), BnF 86,876, SLUB 14,118.

## 4. Approaches

| | Approach | Trade-off |
|---|---|---|
| **A (chosen)** | Central typed tables (`recording`, `person`, `copy`) plus one row per source statement (`mention`) | Fast, indexable queries for search and pages. Provenance comes from the `mention` row itself, so no separate claims table is needed in this version. |
| B | Everything as statements (subject, property, value, source), Wikidata-style | Maximal flexibility, but every page and count becomes a slow, complex query over millions of rows. |
| C | One table per source (`slub_item`, `dnb_record`, …) under a thin linking layer | Simplest import, but each new source needs new tables and the frontend must query all of them. |

The owner accepted A in the lean form described here.

## 5. Concepts

- **Recording:** one matrix, i.e. one recorded disc side, identified by the
  normalised matrix key (`lindstrom|XXB|8238|`). Takes are attributes of mentions,
  not separate recordings (the key excludes the take).
- **Mention:** what one source record says about one matrix: label as written,
  matrix as written, title as on the disc, catalogue number, date as written, and
  who performs. All sources produce mentions.
- **Copy:** a physical disc held by an institution, with shelfmark and, if
  digitised, a listen link. Only *holding* sources produce copies. A mention from
  Discogs never creates a copy.
- **Holding vs documentation:** `source.kind`. SLUB, DNB, BnF are `holding`;
  Discogs is `discography`. On a recording page this becomes "Preserved in: …" and
  "Documented in: …". A recording known only from documentation is shown as
  "known, no copy in a public collection found".
- **Link:** the assignment of a mention to a recording, with status candidate /
  confirmed / rejected, method and confidence.

## 6. Schema

Migration 001. Comments state intent; types and names may be refined by the
builder if the intent is kept.

```sql
create extension if not exists pg_trgm;
create extension if not exists unaccent;

-- Sources and their licence
create table source (
  id           smallserial primary key,
  code         text not null unique,          -- 'slub', 'dnb', 'bnf', 'discogs'
  name         text not null,
  kind         text not null check (kind in ('holding', 'discography')),
  licence      text not null,                 -- 'CC0', 'Licence Ouverte 2.0', ...
  attribution  text,                          -- required attribution text, if any
  publishable  boolean not null default false -- only cleared sources appear publicly
);

-- One row per import run, for "data as of" and for diagnosing runs
create table import_run (
  id           bigserial primary key,
  source_id    smallint not null references source(id),
  started_at   timestamptz not null default now(),
  finished_at  timestamptz,
  status       text not null default 'running' check (status in ('running','done','failed')),
  n_new        integer not null default 0,
  n_changed    integer not null default 0,
  n_unchanged  integer not null default 0,
  n_withdrawn  integer not null default 0,
  note         text
);

-- Raw record as delivered by the source; never deleted
create table source_record (
  id             bigserial primary key,
  source_id      smallint not null references source(id),
  external_id    text not null,               -- DDB item id, DNB IDN, BnF ARK, Discogs release id
  payload        jsonb not null,
  payload_hash   text not null,               -- detects changes between runs
  first_seen_at  timestamptz not null default now(),
  last_seen_at   timestamptz not null default now(),
  withdrawn_at   timestamptz,                 -- set when a run no longer delivers it
  last_run_id    bigint references import_run(id),
  unique (source_id, external_id)
);

-- A recording = one normalised matrix key. Public, permanent ID.
create table recording (
  id           bigserial primary key,
  matrix_key   text not null unique,          -- MatrixKey.key, e.g. 'lindstrom|XXB|8238|'
  family       text not null,                 -- MatrixKey.family
  prefix       text not null default '',
  number       text not null,
  suffix       text not null default '',
  created_at   timestamptz not null default now()
);

-- Merged recordings keep resolving: old id -> surviving id (HTTP 301)
create table recording_redirect (
  old_id       bigint primary key,
  new_id       bigint not null references recording(id),
  merged_at    timestamptz not null default now()
);

-- What one source record says about one matrix
create table mention (
  id                 bigserial primary key,
  source_record_id   bigint not null references source_record(id),
  matrix_raw         text not null default '', -- as written; '' if the record has none
  matrix_variants    text[] not null default '{}', -- further values for the same side (Discogs)
  side               text,                     -- 'A', 'B', 'Side 1' if the source says so
  label              text,                     -- as written in the source
  catalog_no         text,
  take               smallint,
  matrix_uncertain   boolean not null default false,
  normalizer_version text not null,            -- version of normalize_matrix used
  title              text,                     -- as on the disc, never translated
  date_text          text,                     -- '1902-09?', '28.11.1928', as written
  year_from          smallint,                 -- earliest possible year (sorting, filters)
  year_to            smallint,                 -- latest possible year
  catalog_url        text,                     -- the source's own page for this record
  recording_id       bigint references recording(id), -- null: not linked
  link_status        text check (link_status in ('candidate','confirmed','rejected')),
  link_method        text,                     -- see section 8
  link_confidence    numeric(3,2),
  unique (source_record_id, matrix_raw)
);

-- Hand-made link decisions. Keyed by the source's own identifiers, so they
-- survive any re-import and re-creation of mention rows.
create table link_decision (
  source_id    smallint not null references source(id),
  external_id  text not null,
  matrix_raw   text not null default '',
  recording_id bigint not null references recording(id),
  status       text not null check (status in ('confirmed','rejected')),
  reason       text,
  decided_by   text not null,
  decided_at   timestamptz not null default now(),
  primary key (source_id, external_id, matrix_raw, recording_id)
);

-- A physical copy held by an institution (holding sources only)
create table copy (
  id           bigserial primary key,
  mention_id   bigint not null references mention(id),
  institution  text not null,                 -- 'SLUB Dresden'
  rism_siglum  text,                          -- 'D-Dl', 'D-LEdm', 'F-Pn'
  shelfmark    text,                          -- e.g. 'Fon-SNP-B 6658'
  digitised    boolean not null default false,
  listen_url   text,                          -- only if digitised
  access_note  text                           -- e.g. 'reading room only', if known
);

-- Persons with authority IDs. Public, permanent ID.
create table person (
  id           bigserial primary key,
  name         text not null,                 -- preferred form, e.g. 'Tauber, Richard'
  birth_text   text,
  death_text   text,
  gnd          text unique,
  wikidata     text unique,
  viaf         text,
  musicbrainz  text,
  discogs      text,
  bnf          text,
  isni         text[] not null default '{}'   -- one person can have several
);

create table person_redirect (
  old_id       bigint primary key,
  new_id       bigint not null references person(id),
  merged_at    timestamptz not null default now()
);

-- Who performs on a side, according to one mention
create table mention_person (
  mention_id        bigint not null references mention(id),
  position          smallint not null,        -- order as in the source
  name_as_credited  text not null,            -- 'Sung by Enrico Caruso'
  role              text,                     -- as given: 'Tenor', 'Dirigent', 'Komponist'
  authority_hint    text,                     -- ID the source gave: 'gnd:118620967', 'isni:...', 'discogs:560804'
  person_id         bigint references person(id), -- null: not resolved
  primary key (mention_id, position)
);

-- Search support
create index mention_matrix_trgm  on mention using gin (matrix_raw gin_trgm_ops);
create index mention_catalog_trgm on mention using gin (catalog_no gin_trgm_ops);
create index mention_title_fts    on mention using gin (to_tsvector('simple', unaccent(coalesce(title,''))));
create index recording_key_trgm   on recording using gin (matrix_key gin_trgm_ops);
create index person_name_trgm     on person using gin (name gin_trgm_ops);
create index mention_person_credited_trgm on mention_person using gin (name_as_credited gin_trgm_ops);
create index mention_recording    on mention (recording_id);
create index mention_person_person on mention_person (person_id);
create index copy_mention         on copy (mention_id);
```

Note: `unaccent()` is not immutable in PostgreSQL, so the full-text index needs an
immutable wrapper function (builder's detail).

## 7. Import flow (same for new sources and repeated runs)

One importer module per source turns a raw record into mentions, copies and
mention persons. Everything else is shared:

1. Start an `import_run`.
2. For each delivered record: upsert `source_record` by `(source_id, external_id)`.
   New → insert. Same `payload_hash` → only update `last_seen_at`. Different hash →
   update payload and re-derive its mentions, copies and mention persons.
3. Records of this source not seen in a *complete* run get `withdrawn_at`. They stay
   in the database; their mentions are hidden from public pages. Partial runs (for
   example a resumed harvest) never withdraw anything.
4. Link (section 8) all new and changed mentions.
5. Close the run with its counts.

Re-deriving a record replaces its mention rows; this is safe because hand-made
decisions live in `link_decision`, keyed by source identifiers, and are re-applied
in step 4. Recording and person IDs are never deleted; merges go through the
redirect tables.

A new source needs a row in `source` and an importer module; no schema change.

Source specifics for the first import:

| Source | kind | mention from | copy | persons |
|---|---|---|---|---|
| SLUB (via DDB) | holding | one per matrix value in the item | SLUB Dresden, D-Dl, shelfmark (`Fon-SNP-…`), digitised, listen link = DDB item page | names with role, GND from the item view |
| DNB | holding | MARC 028 ind1=1 per value; label/catalogue no. from 028 ind1=3 | DNB Musikarchiv, D-LEdm; digitised if a 776 reproduction exists (access conditions to be checked) | free text in 245/500 only, no IDs |
| BnF | holding | UNIMARC 071 ind1=1; label/catalogue no. from 071 ind1=0 | BnF, F-Pn; digitised + listen link if 856 points to Gallica | 70x with BnF authority ID and ISNI |
| Discogs | discography | one per **side** (see below) | none | release artists (see section 10 on IDs) |

Further source rules (builder's calls):
- **Discogs sides:** Discogs often lists several values per side, e.g.
  `Label side A: King.9007` and `Runout side A: K 9007-1-MA`. Values are grouped by
  side (from the identifier description). One mention per side; `matrix_raw` is the
  first value that parses with a researched rule, preferring runout over label
  values; the other values go into an extra column `matrix_variants text[]` (shown
  on the page, also searched, not used for the key). The unique constraint for
  Discogs mentions is therefore effectively per side; keep
  `unique (source_record_id, matrix_raw)` and add `side` handling in the importer.
  Values without a side description are one mention each.
- **DNB reproductions:** the 4,372 reproduction records (leader type `a`, field 776
  pointing to the original) do not create mentions. They set `digitised`,
  `listen_url` and `access_note` on the copy of the original they point to.
- **DNB duplicates:** the harvest queried per label, so some IDNs occur twice; the
  importer de-duplicates by IDN.
- **Complete run:** a run counts as complete only when every query part of the
  harvest has finished; only complete runs may set `withdrawn_at`.
- **DNB performers:** the DNB has performer names only in free text (245 `$c`, 500).
  Each such statement becomes one `mention_person` row with `name_as_credited` set
  and `role` and `person_id` empty, so DNB recordings are findable by performer
  name. No automatic resolution to persons.

## 8. Linking rules

- A mention whose matrix parses (`MatrixKey.number` present) is linked to the
  recording with its key; the recording is created if it does not exist. This
  includes uncertain keys (labels without researched rules): such recordings are
  public, and all their links are candidates, shown marked (frontend design 5.2).
- Status is computed **per recording, not per mention, and independent of import
  order** (builder's call, to keep badges stable between runs). Whenever a mention
  of a recording is new, changed, withdrawn or decided by hand, all its mentions
  are re-evaluated:
  1. The **anchor** is chosen deterministically: a hand-confirmed mention if any;
     otherwise a mention from a holding source; otherwise any mention; ties broken
     by the lowest `source_record.id`. Withdrawn and rejected mentions are never
     anchors.
  2. **confirmed** (method `matrix_exact+title`): the key comes from a researched
     family (`uncertain` false) and the mention is the anchor or its title is
     similar to the anchor's title. Discogs titles are release titles
     ("A-side / B-side") or per-side track titles: compare with each part.
  3. **candidate** (method `matrix_exact` or `matrix_uncertain`): otherwise.
- A matching `link_decision` always overrides: `confirmed` sets that link;
  `rejected` leaves the mention unlinked to that recording (`recording_id` null,
  `link_status` 'rejected'). Rejected links are never shown publicly.
- Mentions without a parseable matrix stay unlinked but remain findable by title,
  catalogue number and raw matrix.
- When `normalize_matrix` changes, mentions with an older `normalizer_version` are
  re-normalised; recordings that end up with the same key are merged (redirect),
  recordings left without mentions are kept (never deleted) but not listed.
- **Splits** (builder's call): when a rule change gives the mentions of one
  recording two different keys, the existing ID stays with the group that holds the
  anchor (step 1 above); the other group gets a new recording. The old page keeps
  showing its recording, with a note "see also" pointing to the new one, so a cited
  ID never stops resolving. A split is logged in the import run's note.

The similarity threshold and the similarity measure (trigram on normalised titles is
the starting point) are left to the builder and are tuned on the samples already
checked by hand (phase 0 report).

## 9. Persons and authority data

- `mention_person` keeps the name exactly as credited and any ID the source gave.
- Persons are created from IDs only: GND (SLUB), BnF authority / ISNI (BnF),
  Discogs artist ID. One Wikidata SPARQL batch lookup per ID type fills the other
  IDs (GND ↔ Wikidata ↔ ISNI ↔ VIAF ↔ MusicBrainz ↔ Discogs ↔ BnF) and life dates.
- Merging (builder's call): records that share a **GND or Wikidata ID** are the same
  person and are merged automatically. If other IDs (ISNI, VIAF, BnF, Discogs) would
  join two persons that have *different* GND or Wikidata IDs, nothing is merged; the
  conflict is logged for review. This keeps one wrong Wikidata entry from merging two
  real people under one permanent ID.
- Names without any ID are not resolved automatically (briefing section 8). The page
  shows them as credited.

Measured coverage (2026-11-30), share of persons / share of credits:

| Starting point | in Wikidata | with GND | with BnF | with ISNI | with VIAF | with Discogs |
|---|---|---|---|---|---|---|
| SLUB GND (3,159 persons, 40,590 credits) | 92.5 % / 97.9 % | (start) | 62.7 % / 86.2 % | 82.3 % / 94.7 % | 92.4 % / 97.8 % | 56.0 % / 82.3 % |
| BnF ISNI (8,637 persons, 62,090 credits) | 74.1 % / 83.9 % | 60.4 % / 70.4 % | 71.2 % / 81.9 % | (start) | 73.9 % / 83.6 % | 58.8 % / 75.0 % |

Ambiguous matches (one ID on two Wikidata items): 0.1 %. Cross-check through the
GND's own links (lobid-gnd `sameAs`, sample of 150 SLUB GNDs, 146 found): Wikidata
94.5 %, VIAF 97.3 %, ISNI 80.1 %, Library of Congress 77.4 %, but BnF only 42.5 %.
Conclusion: Wikidata is the primary bridge (it links GND and BnF far more often than
the GND itself does); the GND `sameAs` links are a supplement for persons missing in
Wikidata. Of the 15,307 BnF person authority IDs only 8,637 carry an ISNI; the others
can be looked up in Wikidata by BnF ID (P268, which includes the ARK check character,
so the importer must compute or match it).

## 10. Open points the builder must check

- **Discogs artist IDs:** the first extract (`discogs_shellac.jsonl`) kept only
  artist names. Use `discogs_shellac_v2.jsonl` (re-extraction with IDs, identifier
  descriptions and tracks) for the import.
- **DNB listen access:** whether DNB shellac digitisations are freely listenable or
  reading-room only. Fill `copy.access_note` accordingly.
- **BnF licence:** resolved 2026-11-30. Catalogue metadata (also via SRU) are under
  the Licence Ouverte / Open Licence (Etalab) since 1 January 2014, commercial reuse
  included, with source ("Bibliothèque nationale de France") and date. Exceptions:
  Dewey authority records (not used) and digital sound-recording data supplied by
  Sony, Universal, Warner and IDOL (checked via `801 $b` in the full import).
  Commercial reuse of Gallica content itself is licensed; linking is unaffected.
  `publishable` = true. Sources: bnf.fr "Conditions de réutilisations des données
  de la BnF", catalogue.bnf.fr/conditions.do.

## 11. Coverage of the frontend requirements (frontend design, section 6)

| # | Requirement | This version |
|---|---|---|
| 1 | Work with parts | later (new tables `work`, `recording_work`) |
| 2 | Recording ↔ work link | later |
| 3 | Recording set | later (new tables `recording_set`, `recording_set_member`) |
| 4 | Copies with RISM siglum | yes (`copy`) |
| 5 | Fuzzy dates | yes, per mention (`date_text`, `year_from`, `year_to`) |
| 6 | Persons, roles, authority IDs | partly: roles as given, IDs; no pseudonym structure or corporate bodies yet |
| 7 | Stable IDs and redirects | yes for recording and person |
| 8 | Provenance per statement, licence per source | yes (`mention` per source, `source.licence`) |
| 9 | Search support | yes (trigram, full text) |
| 10 | Status on cross-source links | yes (`link_status`, `link_decision`) |
| 11 | Publishable flag | yes (`source.publishable`; withdrawn records hidden) |
| 12 | Counting unit | not applicable until recording sets exist |

## 12. Delivery

Scope (owner's decision 2026-11-30): schema **and the real full import**, in two
stages within one plan:
1. Schema, migration runner, the four importers, linking, tests with sample records.
2. Full import of all harvested data (~1M source records), the Wikidata lookup for
   authority IDs, and a check that search and page queries are fast enough on the
   full data. The frontend session then works on real data.

Raw data for stage 2: DNB and BnF complete; SLUB persons and the Discogs
re-extraction (`discogs_shellac_v2.jsonl`, with artist and label IDs, identifier
descriptions, tracks with positions and credits) were running on 2026-11-30.

- Location: `schellack/db/` (migrations as numbered SQL files, e.g.
  `001_initial.sql`, plus a small runner that records applied files in a
  `schema_migrations` table) and `schellack/importers/` (one module per source).
- Database `schellack` (tests: a database whose name ends in `_test`, as the repo's
  test guard requires) in the existing compose Postgres.
- Raw harvest files stay outside Git (`D:\schellack-daten\`); the importer reads
  them. Harvest scripts move from the session scratchpad into the repo
  (`schellack/harvest/`) as part of this work.
- Tests: unit tests for each importer (real sample records as fixtures, CC0 sources
  only) and for the linking rules; integration tests for migrations, the import
  flow (new / changed / unchanged / withdrawn) and that decisions survive a re-run.

## 13. Left to the builder

- Column types and naming details, additional indexes after measuring queries.
- Batch sizes and transaction boundaries of the import.
- How the importer modules are structured internally.
- Title similarity measure and threshold (section 8).
