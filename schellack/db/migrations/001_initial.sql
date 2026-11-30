-- 001_initial.sql - schema of the shellac catalogue database
-- Source: data model design (docs/superpowers/specs/2026-11-30-schellack-data-model-design.md,
-- section 6), with the refinements listed in the implementation plan, Task 1.

create extension if not exists pg_trgm;
create extension if not exists unaccent;

-- unaccent() is only "stable"; index expressions need immutable functions.
create function schellack_unaccent(text) returns text
  language sql immutable parallel safe
  as $$ select public.unaccent('public.unaccent'::regdictionary, $1) $$;

create function schellack_join(text[]) returns text
  language sql immutable parallel safe
  as $$ select array_to_string($1, ' ') $$;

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
  withdrawn_at   timestamptz,                 -- set when a complete run no longer delivers it
  last_run_id    bigint references import_run(id),
  unique (source_id, external_id)
);

-- A recording = one normalised matrix key. Public, permanent ID.
create table recording (
  id           bigserial primary key,
  matrix_key   text not null unique,          -- MatrixKey.key, e.g. 'lindstrom|B|8238|'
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

-- A rule change split one recording: the old page shows "see also" the new one
create table recording_split (
  from_id      bigint not null references recording(id),
  to_id        bigint not null references recording(id),
  split_at     timestamptz not null default now(),
  run_note     text,
  primary key (from_id, to_id)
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
  link_method        text,                     -- see design section 8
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
  mention_id   bigint not null references mention(id) on delete cascade,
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

-- Other IDs would join persons with different GND/Wikidata IDs: logged, not merged
create table person_conflict (
  id           bigserial primary key,
  person_ids   bigint[] not null,
  ids          jsonb not null,
  reason       text not null,
  detected_at  timestamptz not null default now()
);

-- Who performs on a side, according to one mention
create table mention_person (
  mention_id        bigint not null references mention(id) on delete cascade,
  position          smallint not null,        -- order as in the source
  name_as_credited  text not null,            -- 'Sung by Enrico Caruso'
  role              text,                     -- as given: 'Tenor', 'Dirigent', 'Komponist'
  authority_hints   text[] not null default '{}', -- IDs the source gave: 'gnd:118620967', 'isni:...'
  person_id         bigint references person(id), -- null: not resolved
  primary key (mention_id, position)
);

-- Search support
create index mention_matrix_trgm   on mention using gin (matrix_raw gin_trgm_ops);
create index mention_variants_trgm on mention using gin (schellack_join(matrix_variants) gin_trgm_ops);
create index mention_catalog_trgm  on mention using gin (catalog_no gin_trgm_ops);
create index mention_title_fts     on mention using gin (to_tsvector('simple', schellack_unaccent(coalesce(title,''))));
create index recording_key_trgm    on recording using gin (matrix_key gin_trgm_ops);
create index person_name_trgm      on person using gin (name gin_trgm_ops);
create index mention_person_credited_trgm on mention_person using gin (name_as_credited gin_trgm_ops);
create index mention_person_hints  on mention_person using gin (authority_hints);
create index mention_recording     on mention (recording_id);
create index mention_source_record on mention (source_record_id);
create index mention_person_person on mention_person (person_id);
create index copy_mention          on copy (mention_id);
