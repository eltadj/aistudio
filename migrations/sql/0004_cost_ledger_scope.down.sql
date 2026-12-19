drop index if exists cost_ledger_scope_idx;
alter table cost_ledger drop constraint if exists cost_ledger_scope_check;
alter table cost_ledger drop column if exists scope;
alter table cost_ledger drop column if exists generation_id;
