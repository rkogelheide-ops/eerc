-- 014_person_name_unaccent.sql - person search ignores accents ("Lehar" finds "Lehár").
--
-- Schema only. The web search matches catalogue_unaccent(name) by trigram similarity and
-- ILIKE; this index serves both. person_name_trgm stays for now (add first, remove later).
create index person_name_unaccent_trgm on person using gin (catalogue_unaccent(name) gin_trgm_ops);
