-- 016_recording_link.sql - recordings merged across labels, reversibly
-- (docs/superpowers/specs/2026-12-12-matrix-series-design.md, "Part 2", "Keys per recording").
--
-- Schema only. No backfill here: the merge job fills recording_link and sets
-- mention.own_recording_id in batches.
-- recording_link: one row per merged recording (from_id) and the recording it was merged
-- into (into_id); deleting the row undoes the merge. origin says why: 'evidence' or 'decision'.
-- mention.own_recording_id: the recording the mention had before any merge. null means the
-- mention has not been through a merge run yet; recording_id alone applies.
create table recording_link (
  from_id    bigint primary key references recording(id),
  into_id    bigint not null references recording(id),
  origin     text not null check (origin in ('evidence', 'decision')),
  evidence   jsonb not null default '{}',
  linked_at  timestamptz not null default now(),
  check (from_id <> into_id)
);
create index recording_link_into_id_idx on recording_link (into_id);

alter table mention add column own_recording_id bigint references recording(id);
create index mention_own_recording_id_idx on mention (own_recording_id)
  where own_recording_id is not null;
