-- What a ledger amount rests on, and traceable corrections (ST-12, ADR 0006).
-- basis: estimate (our price rules), provider (the amount the provider reported or billed),
-- fake (a test back end), repricing (a correction of our rules), reconciliation (a correction
-- from the provider's billing). An adjustment is a signed amount that corrects a settlement;
-- nothing already written is changed.
alter table cost_ledger
  add column basis text,
  add column note text not null default '',
  add column provider_request_id text,
  add column corrects_id uuid references cost_ledger(id);
update cost_ledger set basis = case when starts_with(provider, 'fake.') then 'fake' else 'estimate' end;
alter table cost_ledger alter column basis set not null;
alter table cost_ledger alter column basis set default 'estimate';
alter table cost_ledger add constraint cost_ledger_basis_check
  check (basis in ('estimate','provider','fake','repricing','reconciliation'));

alter table cost_ledger drop constraint cost_ledger_kind_check;
alter table cost_ledger add constraint cost_ledger_kind_check
  check (kind in ('reservation','settlement','release','adjustment'));
alter table cost_ledger drop constraint cost_ledger_reservation_link_check;
alter table cost_ledger add constraint cost_ledger_reservation_link_check
  check ((kind in ('reservation','adjustment')) = (reservation_id is null));
alter table cost_ledger add constraint cost_ledger_adjustment_link_check
  check ((kind = 'adjustment') = (corrects_id is not null));
alter table cost_ledger drop constraint cost_ledger_usd_check;
alter table cost_ledger add constraint cost_ledger_usd_check
  check (usd >= 0 or kind = 'adjustment');
create unique index cost_ledger_adjustment_idx on cost_ledger (corrects_id, basis)
  where corrects_id is not null;
create index cost_ledger_generation_idx on cost_ledger (generation_id);

-- What the provider said about the call: request id, reported cost, token usage.
alter table generations add column billing jsonb;
