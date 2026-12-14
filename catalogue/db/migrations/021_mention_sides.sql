-- 021_mention_sides.sql - one mention per side for Discogs releases without a matrix value (#77,
-- docs/superpowers/specs/2026-12-13-discogs-sides-design.md).
--
-- A Discogs release is split into one mention per side; sides without a matrix value all have
-- matrix_raw = '' and differ only in side, so the key becomes (source_record_id, matrix_raw,
-- side). nulls not distinct keeps one mention per record for a missing side.
-- mention.side_uncertain: the side was assigned by the order rule (the n-th side-less value
-- belongs to the n-th side). Not the same as mention_work.side_uncertain, which means the
-- title covers both sides.
-- work_recheck: written by "rederive-sides" (works and keys whose mentions changed), consumed
-- by "build-works", which empties the row once it has rebuilt them.
-- Schema only: no backfill here.

alter table mention add column side_uncertain boolean not null default false;

alter table mention drop constraint mention_source_record_id_matrix_raw_key;
alter table mention add constraint mention_source_record_matrix_side_key
  unique nulls not distinct (source_record_id, matrix_raw, side);

create table work_recheck (
  source_record_id bigint primary key references source_record(id) on delete cascade,
  work_ids         bigint[] not null default '{}',
  keys             text[] not null default '{}',
  created_at       timestamptz not null default now()
);
