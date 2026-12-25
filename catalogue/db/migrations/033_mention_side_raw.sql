-- 033_mention_side_raw.sql - keep what the source wrote for the side (#253).
--
-- Schema only. mention.side holds the normalised side (A/B); side_raw holds the source's own
-- designation ($v "1", a Discogs token, "200$c", "_02"). Nullable and added without a default, so no
-- rows are rewritten; the importers fill it at the next build.

alter table mention add column if not exists side_raw text;
