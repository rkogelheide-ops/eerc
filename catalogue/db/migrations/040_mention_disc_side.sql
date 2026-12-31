-- 040_mention_disc_side.sql - which entries share a side of a joined disc (#381).
--
-- Schema only. Build step B5b fills the table after the disc merge; B5c links open credits to the
-- person a copy credits on the same side (link method disc_side), B5d unites the works of a side (see
-- docs/superpowers/specs/2026-12-31-build-order-discs-381.md). The check is added "not valid", which
-- needs no scan of the existing rows; 041 validates it in its own transaction, so the scan does not
-- run under the access exclusive lock this file takes (each migration file is one transaction).

create table mention_disc_side (
  mention_id bigint primary key references mention(id) on delete cascade,
  side_id    bigint not null,                 -- the lowest mention id of the side
  how        text not null check (how in ('matrix', 'title'))
);
create index mention_disc_side_side on mention_disc_side (side_id);

alter table mention_person drop constraint if exists mention_person_link_method_check;
alter table mention_person add constraint mention_person_link_method_check
  check (link_method in ('authority', 'recording_context', 'unique_name', 'work_composer', 'ensemble_members',
                         'dominant_name', 'title_person', 'disc_side')) not valid;
