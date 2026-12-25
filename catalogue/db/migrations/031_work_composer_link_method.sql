-- 031_work_composer_link_method.sql - allow the credit link method work_composer (#299).
--
-- Schema only. Rule W links a surname-only library credit to the composer of the work linked to
-- the same mention (catalogue.work_composer_links). The check is added "not valid", which needs no
-- scan of the existing rows; 032 validates it in its own transaction, so the scan does not run
-- under the access exclusive lock this file takes (each migration file is one transaction).

alter table mention_person drop constraint if exists mention_person_link_method_check;
alter table mention_person add constraint mention_person_link_method_check
  check (link_method in ('authority', 'recording_context', 'unique_name', 'work_composer')) not valid;
