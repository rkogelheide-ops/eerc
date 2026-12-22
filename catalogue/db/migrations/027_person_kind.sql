-- 027_person_kind.sql - what a person row stands for (#64, #162,
-- docs/superpowers/specs/2026-12-22-person-kinds-design.md).
--
-- Schema only, with a constant default (no table rewrite). Filled by build stage B2 (step
-- "kinds", catalogue.person_kinds): 'ensemble' for orchestras, choirs, bands and other groups,
-- 'placeholder' for credits that name no one ("unbekannter Urheber", "verschiedene Interpreten"),
-- 'person' otherwise. Rows read as 'person' until the next build.

alter table person
  add column kind text not null default 'person' check (kind in ('person', 'ensemble', 'placeholder'));
