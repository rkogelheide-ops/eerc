-- 017_drop_person_name_trgm.sql - drop the old trigram index on person.name (issue #92).
--
-- Schema only. Since migration 014 the person search uses person_name_unaccent_trgm on
-- catalogue_unaccent(name); person_name_trgm (migration 001) was kept for backward
-- compatibility (add first, remove later). No query matches person.name with %, ilike or
-- similarity any more.
drop index if exists person_name_trgm;
