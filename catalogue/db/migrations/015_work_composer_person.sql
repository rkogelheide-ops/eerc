-- 015_work_composer_person.sql - index for "works of a composer" (person page, issue #69;
-- docs/superpowers/plans/2026-12-11-works-website.md, Task 6).
--
-- Schema only. Every person page looks up the works the person composed; without this index
-- that is a full scan of work. Also serves the foreign key work.composer_person_id -> person.
create index work_composer_person on work (composer_person_id) where composer_person_id is not null;
