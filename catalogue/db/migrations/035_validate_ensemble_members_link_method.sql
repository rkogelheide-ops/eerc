-- 035_validate_ensemble_members_link_method.sql - validate the link method check of 034 (#266).
--
-- Schema only. Validating takes a share update exclusive lock only, so reads and writes of
-- mention_person go on while the existing rows are checked.

alter table mention_person validate constraint mention_person_link_method_check;
