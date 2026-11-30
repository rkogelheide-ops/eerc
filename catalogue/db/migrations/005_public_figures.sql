-- 005_public_figures.sql - snapshot of the public figures shown on the start and sources pages.
-- Computing them reads every mention and source record (seconds to minutes on the full data),
-- so the pipeline writes them here after each run (catalogue/figures.py) and the website
-- only reads this table. One row per source, plus one row with source_id null for the totals.

create table public_figures (
  source_id    smallint references source(id),   -- null: totals over all sources
  statements   bigint not null,
  recordings   bigint not null,
  copies       bigint not null,
  digitised    bigint not null,
  listenable   bigint not null,
  computed_at  timestamptz not null default now()
);

create unique index public_figures_source on public_figures (coalesce(source_id, 0));
