-- 028_person_profile.sql - facts about a person from the GND and Wikidata (#116,
-- docs/superpowers/specs/2026-12-22-gnd-profiles-design.md).
--
-- Schema only. Filled by build stage B2 (step "profiles", catalogue.person_profiles) from the
-- authority store; empty until the next build. Kept apart from person.birth_text/death_text,
-- which come from our source records. One row per person with at least one value;
-- placeholders get none, ensembles only types, occupations and variants.
-- gender: 'male', 'female' or another Wikidata QID, never derived from names.
-- birth/death: 'YYYY', 'YYYY-MM' or 'YYYY-MM-DD'; Wikidata wins, the GND fills gaps.
-- Places, occupations and variants come from the GND record (lobid).

create table person_profile (
  person_id        bigint primary key references person(id) on delete cascade,
  gnd_types        text[] not null default '{}',
  gender           text,
  gender_source    text check (gender_source in ('wikidata', 'gnd')),
  birth            text,
  birth_source     text check (birth_source in ('wikidata', 'gnd')),
  death            text,
  death_source     text check (death_source in ('wikidata', 'gnd')),
  birth_place      text,
  birth_place_gnd  text,
  death_place      text,
  death_place_gnd  text,
  occupations      jsonb not null default '[]',
  variants         text[] not null default '{}'
);
