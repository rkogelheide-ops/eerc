-- 026_recording_year.sql - one year per recording from all its mentions (#129,
-- docs/superpowers/specs/2026-12-20-recording-year-design.md).
--
-- Schema only. Filled by build step B7: among the confirmed public mentions of a recording with a
-- precise year (at most three calendar years), the one with the earliest year_from gives the
-- recording year; year_mention_id names it. Null when no such mention exists. The recording year is
-- never written into mention.year_from and is no evidence for merges (B4, B5 run before B7).

alter table recording
  add column year_from       int,
  add column year_to         int,      -- set whenever year_from is (= year_from for one year)
  add column year_mention_id bigint references mention(id) on delete set null;
