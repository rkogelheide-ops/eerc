-- 029_mention_derived.sql - performers and works carried across the entries of one recording (#129,
-- docs/superpowers/specs/2026-12-22-recording-facts-design.md).
--
-- Schema only. Filled by build step B8 (rebuild.stage_b_facts): a confirmed public entry without a
-- linked performer (or without a work link) receives those of the other confirmed public entries of
-- the same recording; origin_mention_id names the entry it comes from. Readers (website, gate) join a
-- row only while receiver and origin are confirmed entries of the same recording (catalogue.recording_facts).
-- No merge, duplicate, kind or figures step reads these tables: derived facts are never evidence.

create table mention_derived_person (
  mention_id        bigint not null references mention(id) on delete cascade,
  person_id         bigint not null references person(id) on delete cascade,
  role_category     text not null,
  origin_mention_id bigint not null references mention(id) on delete cascade,
  primary key (mention_id, person_id, role_category)
);
create index mention_derived_person_person on mention_derived_person (person_id);
create index mention_derived_person_origin on mention_derived_person (origin_mention_id);  -- cascades on mention deletes

create table mention_derived_work (
  mention_id        bigint not null references mention(id) on delete cascade,
  work_id           bigint not null references work(id) on delete cascade,
  origin_mention_id bigint not null references mention(id) on delete cascade,
  title_kind        text,
  method            text not null,
  primary key (mention_id, work_id)
);
create index mention_derived_work_work on mention_derived_work (work_id);
create index mention_derived_work_origin on mention_derived_work (origin_mention_id);
