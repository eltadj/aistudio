alter table generations drop column if exists billing;
drop index if exists cost_ledger_generation_idx;
drop index if exists cost_ledger_adjustment_idx;
delete from cost_ledger where kind = 'adjustment';
alter table cost_ledger drop constraint if exists cost_ledger_usd_check;
alter table cost_ledger add constraint cost_ledger_usd_check check (usd >= 0);
alter table cost_ledger drop constraint if exists cost_ledger_adjustment_link_check;
alter table cost_ledger drop constraint if exists cost_ledger_reservation_link_check;
alter table cost_ledger add constraint cost_ledger_reservation_link_check
  check ((kind = 'reservation') = (reservation_id is null));
alter table cost_ledger drop constraint if exists cost_ledger_kind_check;
alter table cost_ledger add constraint cost_ledger_kind_check
  check (kind in ('reservation','settlement','release'));
alter table cost_ledger drop constraint if exists cost_ledger_basis_check;
alter table cost_ledger
  drop column if exists corrects_id,
  drop column if exists provider_request_id,
  drop column if exists note,
  drop column if exists basis;
