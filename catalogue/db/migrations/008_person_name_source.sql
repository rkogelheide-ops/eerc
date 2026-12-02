-- 008_person_name_source.sql - where person.name came from.
-- Set by catalogue.person_names: 'gnd' (GND preferred name, stored "Surname, Given")
-- or 'wikidata' (item label). Null: the name the person was created with (from a
-- credit), or not refreshed yet. The website turns only GND names into direct order.

alter table person
  add column name_source text check (name_source in ('gnd', 'wikidata'));
