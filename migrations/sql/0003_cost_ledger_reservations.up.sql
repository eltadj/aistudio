-- Links a settlement or release to its reservation (ADR 0003).
alter table cost_ledger add column reservation_id uuid references cost_ledger(id);
alter table cost_ledger add constraint cost_ledger_reservation_link_check
  check ((kind = 'reservation') = (reservation_id is null));
alter table cost_ledger add constraint cost_ledger_usd_check check (usd >= 0);
-- At most one settlement or release per reservation.
create unique index cost_ledger_closing_idx on cost_ledger (reservation_id)
  where reservation_id is not null;
create index cost_ledger_episode_idx on cost_ledger (episode_id, kind);
create index cost_ledger_created_idx on cost_ledger (created_at);
