-- 006_lookup_indexes.sql - covering indexes for per-row public checks.
-- Person suggestions in search and the person page check each credited mention for
-- being public (mention -> source_record -> source), one lookup per credit (~4,000 for
-- Caruso). These indexes answer the lookups by index-only scans instead of reading
-- the wide heaps (source_record holds the raw payload). Measured on the full data:
-- the person suggestion query for "Caruso" 186 -> 98 ms (docs/catalogue-import-report.md).

create index mention_id_cover on mention (id) include (source_record_id, recording_id);
create index source_record_public on source_record (id) include (source_id) where withdrawn_at is null;
