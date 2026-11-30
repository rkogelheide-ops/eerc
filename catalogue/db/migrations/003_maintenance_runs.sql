-- 003_maintenance_runs.sql - runs that span all sources (re-normalisation) have no source
alter table import_run alter column source_id drop not null;
comment on column import_run.source_id is 'null: maintenance run across all sources, e.g. re-normalisation';
