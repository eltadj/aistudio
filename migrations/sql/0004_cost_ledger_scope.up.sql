-- Who a cost is for, and which generation made it (docs/plan.md section 7, revision 2; M3-10).
-- The foreign key generation_id -> generations(id) is added with the generations table (L1-01).
alter table cost_ledger
  add column generation_id uuid,
  add column scope text not null default 'episode';
update cost_ledger set scope = 'system' where episode_id is null;
alter table cost_ledger add constraint cost_ledger_scope_check
  check (scope in ('episode','lab','system'));
create index cost_ledger_scope_idx on cost_ledger (scope, kind, created_at);
