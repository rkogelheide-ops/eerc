-- 024_mention_recording_place.sql - the recording place apart from the date text (#193)
--
-- Schema only. SBN gives the recording place in 922 $s; the importer wrote it into date_text
-- ("1925-03-16, Milano"). It now goes into its own column and date_text keeps the date only.
-- The column fills with the next build; until then it is null. Backward compatible: nothing
-- reads date_text for a place.

alter table mention add column recording_place text;
