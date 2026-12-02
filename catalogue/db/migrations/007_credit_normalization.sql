-- 007_credit_normalization.sql - per-credit normalised role, source line and link method.
-- role_category / role_term are filled at import (catalogue.roles) and by
-- catalogue.persons.backfill_roles for existing rows; source_text keeps the source line
-- a credit was parsed from; link_method records how person_id was found.

alter table mention_person
  add column role_category text,
  add column role_term     text,
  add column source_text   text,
  add column link_method   text
    check (link_method in ('authority', 'recording_context', 'unique_name'));

update mention_person set link_method = 'authority' where person_id is not null;
