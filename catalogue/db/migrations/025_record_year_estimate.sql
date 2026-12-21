-- 025_record_year_estimate.sql - years estimated from catalogue-number neighbours (#227,
-- docs/superpowers/specs/2026-12-20-year-estimates-design.md).
--
-- Schema only. Filled by build step B6: a public record without a precise year of its own gets
-- the median year of at least three dated records of the same label scope and prefix whose
-- catalogue numbers lie within 100 of its own, if their years span at most one year. The basis
-- is kept with the estimate. Estimates are never written into mention.year_from and never
-- serve as neighbours.

create table record_year_estimate (
  source_record_id bigint primary key references source_record(id) on delete cascade,
  year             int not null,
  neighbours       int not null,      -- dated records the estimate rests on
  year_lo          int not null,      -- their earliest and latest year
  year_hi          int not null,
  number_lo        bigint not null,   -- their lowest and highest catalogue number
  number_hi        bigint not null,
  catalog_key      text not null      -- the record's key the estimate is for
);
