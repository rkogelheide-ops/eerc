-- 038_title_person_link_method.sql - allow the credit link method title_person (#380).
--
-- Schema only. Build step B2b links an open library author credit to the person whom the other
-- sources credit for the same title and surname (see the spec of #380). The check is added "not
-- valid", which needs no scan of the existing rows; 039 validates it in its own transaction, so the
-- scan does not run under the access exclusive lock this file takes (each migration file is one
-- transaction).

alter table mention_person drop constraint if exists mention_person_link_method_check;
alter table mention_person add constraint mention_person_link_method_check
  check (link_method in ('authority', 'recording_context', 'unique_name', 'work_composer', 'ensemble_members',
                         'dominant_name', 'title_person')) not valid;
