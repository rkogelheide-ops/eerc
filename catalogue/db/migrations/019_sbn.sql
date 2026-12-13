-- 019_sbn.sql - the Italian union catalogue SBN as fifth source, and SBN authority IDs
-- as person IDs (design: docs/superpowers/specs/2026-12-13-sbn-import-design.md, #151).
-- The licence is the strictest one ICCU has documented for OPAC SBN data; the frontend
-- adds the retrieval date from the latest import_run, as for the BnF.

insert into source (code, name, kind, licence, attribution, publishable) values
  ('sbn', 'OPAC SBN (ICCU)', 'holding', 'CC BY 3.0 IT', 'Fonte: OPAC SBN (ICCU)', true);

-- SBN authority ID (e.g. IT\ICCU\DDSV\025927; Wikidata P396). Not unique, like bnf and
-- discogs: SBN has duplicate authority records, and persons are merged only through
-- GND or Wikidata (catalogue/persons.py).
alter table person add column sbn text;
create index person_sbn on person (sbn);
