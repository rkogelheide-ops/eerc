-- 013_disc_merge.sql - the disc a record had before any merge, so merges are reversible
-- (docs/superpowers/specs/2026-12-05-disc-merge-design.md, "Data model").
--
-- Schema only. No backfill here: the job that merges discs sets own_disc_id in batches.
-- null means the record has not been through a merge run yet; disc_id alone applies.
alter table source_record add column own_disc_id bigint references disc(id);
