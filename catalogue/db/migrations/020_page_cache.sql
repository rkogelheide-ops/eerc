-- 020_page_cache.sql - pre-rendered heavy person and work pages (#111,
-- docs/superpowers/specs/2026-12-13-page-cache-design.md).
--
-- Page 1 of the heaviest person and work pages (path without query string, e.g.
-- /en/person/12). The pipeline job "prerender" (catalogue/prerender.py) writes the rows; the
-- website only reads them and serves a row when its render_version equals the app's (a hash
-- over the code and the HTML-shaping settings) and the person or work still exists.
-- data_version: max(public_figures.computed_at) the page was rendered for; null when no
-- figures were stored yet. Truncating the table is always safe: the pages then render live.
-- Schema only: the first fill is the job "prerender".

create table page_cache (
  path            text primary key,
  data_version    timestamptz,
  render_version  text not null,
  body            text not null,
  rendered_at     timestamptz not null default now(),
  render_ms       integer not null
);
