-- 036_dominant_name_link_method.sql - allow the credit link method dominant_name (#364).
--
-- Schema only. Build step B3c links an open credit to the person who dominates its name (see the
-- spec of #364). The check is added "not valid", which needs no scan of the existing rows; 037
-- validates it in its own transaction, so the scan does not run under the access exclusive lock
-- this file takes (each migration file is one transaction).

alter table mention_person drop constraint if exists mention_person_link_method_check;
alter table mention_person add constraint mention_person_link_method_check
  check (link_method in ('authority', 'recording_context', 'unique_name', 'work_composer', 'ensemble_members',
                         'dominant_name')) not valid;
