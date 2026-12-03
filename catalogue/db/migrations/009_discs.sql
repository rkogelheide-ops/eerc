-- 009_discs.sql - disc level v1 (docs/superpowers/specs/2026-12-02-disc-level-design.md).
-- A disc is a published issue (label + catalogue number with its sides). In v1 every
-- source record is its own disc; later steps merge records into one disc and keep the
-- old id resolving through disc_redirect.
--
-- Schema only. Existing records get their disc and title from the job
-- `python -m catalogue.jobs backfill-discs`; `disc_id set not null` follows in a later
-- migration once every environment has run it.

create table disc (
  id          bigserial primary key,
  created_at  timestamptz not null default now()
);

-- Merged discs keep resolving: old id -> surviving id (HTTP 301). Unused in v1.
create table disc_redirect (
  old_id     bigint primary key,
  new_id     bigint not null references disc(id),
  merged_at  timestamptz not null default now()
);

alter table source_record
  add column disc_id bigint references disc(id),
  add column title text;          -- record-level title as the source gives it

create index source_record_disc on source_record (disc_id);

alter table public_figures add column discs bigint not null default 0;

-- A new record without a disc gets its own.
create function source_record_new_disc() returns trigger language plpgsql as $$
begin
  if new.disc_id is null then
    insert into disc default values returning id into new.disc_id;
  end if;
  return new;
end $$;

create trigger source_record_disc_insert
  before insert on source_record
  for each row execute function source_record_new_disc();
