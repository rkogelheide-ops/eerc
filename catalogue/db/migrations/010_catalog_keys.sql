-- 010_catalog_keys.sql - label registry and normalised catalogue numbers
-- (docs/superpowers/specs/2026-12-02-label-catalog-normalization-design.md, "Data model";
-- plan docs/superpowers/plans/2026-12-03-label-catalog-normalization.md, Task 6).
--
-- Schema only. The label rows are mirrored from catalogue/data/labels.csv by the code
-- (every import and the job `catalog-keys`); the issue rows of existing records are
-- written by the job `python -m catalogue.jobs catalog-keys`.

-- Label registry. The id comes from labels.csv and is never reused (later /label/<id>),
-- so the table draws no ids of its own. Rows are never deleted.
create table label (
  id               bigint primary key,
  name             text not null,              -- canonical display name
  family           text,                       -- matrix family or null
  parent_label_id  bigint references label(id), -- sub-label ("Victor Red Seal" under "Victor")
  dnb_label_code   text,                       -- 'LC 0015'
  discogs_ids      bigint[] not null default '{}',
  wikidata         text
);

-- Cleaned spellings -> label, for SQL joins ('rule' = canonical name, 'hand' = reviewed alias).
create table label_alias (
  alias_norm  text primary key,
  label_id    bigint not null references label(id),
  origin      text not null
);

-- One row per label/catalogue-number pair a record states, one per key (two for side
-- pairs "111495/111496"). A pair without a key (placeholder label or number, number
-- without label) is kept with catalog_key null, so the raw values stay visible.
create table record_issue (
  id                 bigserial primary key,
  source_record_id   bigint not null references source_record(id),
  position           smallint not null,        -- order in the record
  label_raw          text,
  catalog_raw        text,
  label_id           bigint references label(id),
  parent_label_id    bigint,                   -- parent of label_id, for parent/child candidates
  family             text,
  catalog_key        text,                     -- CatalogKey.key, null if none
  catalog_body       text,                     -- CatalogKey.body: the key without the label scope
  kind               text not null default 'disc' check (kind in ('disc', 'side')),
  qualifier          text,
  uncertain          boolean not null default false,
  normalizer_version text not null,
  unique (source_record_id, position, catalog_key)
);
create index record_issue_key on record_issue (catalog_key);
create index record_issue_body on record_issue (catalog_body);
create index record_issue_record on record_issue (source_record_id);

-- catalog_normalizer_version() of the record's issue rows; null = never written.
alter table source_record add column issues_version text;
