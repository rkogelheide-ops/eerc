-- 011_disc_candidates.sql - scored pairs of records that may describe the same disc
-- (docs/superpowers/specs/2026-12-02-label-catalog-normalization-design.md, "Matching";
-- plan docs/superpowers/plans/2026-12-03-label-catalog-normalization.md, Task 8).
--
-- Schema only. The job `python -m catalogue.jobs disc-candidates` rebuilds disc_candidate
-- from record_issue and applies the hand decisions. Merging discs is not part of it.

-- One row per record pair of different sources with an equal catalogue key (same label),
-- or an equal number under a parent and a child label.
create table disc_candidate (
  record_a           bigint not null references source_record(id),
  record_b           bigint not null references source_record(id),
  catalog_key        text,                     -- the shared key (the child's for parent/child)
  relation           text not null check (relation in ('same_label', 'parent_child', 'hand')),
  status             text not null check (status in ('confirmed', 'candidate', 'rejected')),
  evidence           jsonb not null default '{}',
  normalizer_version text not null,
  primary key (record_a, record_b),
  check (record_a < record_b)
);
create index disc_candidate_b on disc_candidate (record_b);

-- Hand decisions, keyed by the sources' own identifiers so they survive re-imports and
-- rebuilds. Side a is the smaller (source_id, external_id). The raw label and number of
-- each side are kept for display only.
create table disc_match_decision (
  source_a     smallint not null references source(id),
  external_a   text not null,
  source_b     smallint not null references source(id),
  external_b   text not null,
  status       text not null check (status in ('confirmed', 'rejected')),
  label_a      text,
  catalog_a    text,
  label_b      text,
  catalog_b    text,
  reason       text,
  decided_by   text not null,
  decided_at   timestamptz not null default now(),
  primary key (source_a, external_a, source_b, external_b)
);
