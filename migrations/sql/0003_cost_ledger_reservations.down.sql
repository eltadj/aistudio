drop index if exists cost_ledger_created_idx;
drop index if exists cost_ledger_episode_idx;
drop index if exists cost_ledger_closing_idx;
alter table cost_ledger drop constraint if exists cost_ledger_usd_check;
alter table cost_ledger drop constraint if exists cost_ledger_reservation_link_check;
alter table cost_ledger drop column if exists reservation_id;
