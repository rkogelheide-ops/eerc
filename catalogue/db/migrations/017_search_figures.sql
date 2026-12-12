-- 017_search_figures.sql - counts the search orders persons and works by (#98,
-- docs/superpowers/specs/2026-12-12-search-speed-design.md).
--
-- Counting them per search read thousands of rows for popular persons and works. They change
-- only through data jobs, so the pipeline writes them here with the public figures
-- (catalogue/figures.py, refresh_figures) and the website only reads them. Only rows with a
-- count above 0. Schema only: the first fill is the job "figures".
-- person_figures.public_credits: distinct public mentions crediting the person.
-- work_figures.public_discs: distinct public discs with a side linked (not rejected) to the work.

create table person_figures (
  person_id       bigint primary key references person(id) on delete cascade,
  public_credits  bigint not null
);

create table work_figures (
  work_id      bigint primary key references work(id) on delete cascade,
  public_discs bigint not null
);
