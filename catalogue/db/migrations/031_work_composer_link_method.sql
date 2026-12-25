-- 031_work_composer_link_method.sql - allow the credit link method work_composer (#299).
--
-- Schema only. Rule W links a surname-only library credit to the composer of the work linked to
-- the same mention (catalogue.work_composer_links). The check is added "not valid" and validated
-- separately, so no write lock is held while the existing rows are checked.

alter table mention_person drop constraint if exists mention_person_link_method_check;
alter table mention_person add constraint mention_person_link_method_check
  check (link_method in ('authority', 'recording_context', 'unique_name', 'work_composer')) not valid;
alter table mention_person validate constraint mention_person_link_method_check;
