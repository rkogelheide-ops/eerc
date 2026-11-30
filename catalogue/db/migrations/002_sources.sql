-- 002_sources.sql - the four sources of the first import (data model design, sections 3 and 10)

insert into source (code, name, kind, licence, attribution, publishable) values
  ('slub', 'SLUB Dresden (via Deutsche Digitale Bibliothek)', 'holding', 'CC0', null, true),
  ('dnb', 'Deutsche Nationalbibliothek', 'holding', 'CC0', null, true),
  -- The frontend adds the retrieval date from the latest import_run, as the licence requires.
  ('bnf', 'Bibliothèque nationale de France', 'holding', 'Licence Ouverte 2.0',
   'Source : Bibliothèque nationale de France', true),
  ('discogs', 'Discogs', 'discography', 'CC0', null, true);
