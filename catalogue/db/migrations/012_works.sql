-- 012_works.sql - the work level: works, variant titles, relations, side <-> work links
-- (docs/superpowers/specs/2026-12-02-work-level-design.md, "Data model";
-- plan docs/superpowers/plans/2026-12-05-work-level-v1.md, Task 1).
--
-- Schema only. Anchor works are loaded by the job `load-works` (GND snapshot), the links
-- and local works by the job `build-works`. The columns for BnF and CCE (v2/v3) are
-- already here so later versions add no table churn.

-- A work: a piece of music with a stable public id. Anchor works carry the authority's
-- id (gnd, bnf, cce_ids); local works are found again by work_key.
create table work (
  id                  bigserial primary key,
  title               text not null,              -- preferred form
  work_type           text,                       -- 'opera', 'aria', 'song', ... (free vocabulary)
  composer_person_id  bigint references person(id),
  composer_text       text,                       -- composer name as given, when no person
  composer_key        text,                       -- normalised surname, for matching
  language            text,
  catalogue_no        text,                       -- 'op. 90', 'KV 525', as text
  origin              text not null check (origin in ('gnd', 'bnf', 'cce', 'local')),
  status              text not null check (status in ('authority', 'candidate', 'confirmed')),
  gnd                 text unique,
  bnf                 text unique,
  cce_ids             text[] not null default '{}',
  ids                 jsonb not null default '{}', -- further ids and cross-anchor links
  work_key            text unique,                 -- local works: composer key | normalised title
  created_at          timestamptz not null default now(),
  updated_at          timestamptz not null default now()
);
create index work_composer_key on work (composer_key);

-- Every title a work is known by; feeds matching and (later) search.
create table work_title (
  work_id     bigint not null references work(id) on delete cascade,
  title       text not null,
  normalized  text not null,
  language    text,
  kind        text not null check (kind in ('preferred', 'variant', 'translation', 'as_recorded')),
  source      text not null,
  unique (work_id, normalized, kind)
);
create index work_title_normalized on work_title (normalized);
create index work_title_trgm on work_title using gin (normalized gin_trgm_ops);

-- Typed relations between works (model: MusicBrainz work-work relation types).
create table work_relation (
  from_work_id  bigint not null references work(id) on delete cascade,
  to_work_id    bigint not null references work(id) on delete cascade,
  type          text not null check (type in ('part_of', 'translation_of', 'arrangement_of',
                                              'contained_in', 'other_version')),
  position      int,                           -- order within the parent, e.g. no. 11
  status        text not null,
  method        text not null,
  source        text,
  primary key (from_work_id, to_work_id, type)
);
create index work_relation_to on work_relation (to_work_id);

-- Further persons of a work (lyricist, librettist, arranger).
create table work_person (
  work_id    bigint not null references work(id) on delete cascade,
  position   smallint not null,
  person_id  bigint references person(id),
  name_text  text,
  role       text not null,
  source     text not null,
  primary key (work_id, position)
);

-- Which work(s) a side carries. Rows vanish with their mention (re-import) and are
-- written again by the next build; hand decisions live in work_link_decision.
create table mention_work (
  mention_id      bigint not null references mention(id) on delete cascade,
  work_id         bigint not null references work(id),
  status          text not null check (status in ('candidate', 'confirmed', 'rejected')),
  method          text not null,
  confidence      numeric(3,2),
  segment         text,                         -- the part of the title that matched
  title_kind      text check (title_kind in ('original', 'translation', 'arrangement', 'contained_in')),
  side_uncertain  boolean not null default false, -- title covers both sides, side unknown
  build_version   text not null,
  primary key (mention_id, work_id)
);
create index mention_work_work on mention_work (work_id);

-- Hand decisions, keyed by the source's own identifiers so they survive re-imports.
create table work_link_decision (
  source_id    smallint not null references source(id),
  external_id  text not null,
  matrix_raw   text not null default '',
  work_id      bigint not null references work(id),
  status       text not null check (status in ('confirmed', 'rejected')),
  reason       text,
  decided_by   text not null,
  decided_at   timestamptz not null default now(),
  primary key (source_id, external_id, matrix_raw, work_id)
);

-- Merged works keep resolving: old id -> surviving id (HTTP 301).
create table work_redirect (
  old_id     bigint primary key,
  new_id     bigint not null references work(id),
  merged_at  timestamptz not null default now()
);

-- Sides that carry no musical work (speech, recitation, sound effects).
create table mention_no_work (
  mention_id     bigint primary key references mention(id) on delete cascade,
  reason         text not null,
  build_version  text not null
);

-- Input digest per mention of the last build, so a repeat build skips unchanged sides, and
-- the local-work keys ('<composer key or ->|<normalised title>') of a side no work matched,
-- so a later side with the same key can form a local work with it without rebuilding all.
create table mention_work_state (
  mention_id      bigint primary key references mention(id) on delete cascade,
  digest          text not null,
  unmatched_keys  text[] not null default '{}'
);
create index mention_work_state_unmatched on mention_work_state using gin (unmatched_keys);
