-- 034_ensemble_members_link_method.sql - allow the credit link method ensemble_members (#266).
--
-- Schema only. Ensemble name linking links an ensemble credit to the ensemble person found through
-- its members (see the spec of #266). The check is added "not valid", which needs no scan of the
-- existing rows; 035 validates it in its own transaction, so the scan does not run under the
-- access exclusive lock this file takes (each migration file is one transaction).

alter table mention_person drop constraint if exists mention_person_link_method_check;
alter table mention_person add constraint mention_person_link_method_check
  check (link_method in ('authority', 'recording_context', 'unique_name', 'work_composer', 'ensemble_members')) not valid;
