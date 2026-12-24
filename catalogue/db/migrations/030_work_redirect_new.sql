-- 030_work_redirect_new.sql - index work redirects by their target (#172).
--
-- Schema only. The website looks up the old ids merged into a work (where new_id = ...); the primary
-- key covers old_id only.

create index if not exists work_redirect_new on work_redirect (new_id);
