-- 004_person_id_indexes.sql - indexes for matching persons by authority IDs.
-- Wikidata rows match persons by any of these IDs (catalogue/persons.py);
-- without them each row scanned the whole person table.

create index person_bnf         on person (bnf);
create index person_discogs     on person (discogs);
create index person_viaf        on person (viaf);
create index person_musicbrainz on person (musicbrainz);
create index person_isni        on person using gin (isni);
