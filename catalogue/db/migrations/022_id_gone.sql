-- 022_id_gone.sql - public IDs removed from the catalogue without a successor (#199)
--
-- Schema only. Step "ids" of a build fills it with every gone ID of its scope; the website
-- answers 410 for these IDs instead of 404.

create table id_gone (
  kind  text   not null,   -- disc, recording, person, work
  id    bigint not null,
  primary key (kind, id)
);
