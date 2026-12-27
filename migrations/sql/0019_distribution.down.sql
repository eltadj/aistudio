DROP TABLE publication_events;
DROP TABLE publications;
DROP TABLE distribution_accounts;
UPDATE cost_ledger SET scope = 'episode' WHERE scope = 'distribution';
ALTER TABLE cost_ledger DROP CONSTRAINT cost_ledger_scope_check;
ALTER TABLE cost_ledger ADD CONSTRAINT cost_ledger_scope_check
  CHECK (scope IN ('episode', 'lab', 'system'));
