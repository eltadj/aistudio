-- ADR 0005: the journey step to reopen, and the character sheet a generation belongs to.
alter table explorations add column step smallint;
alter table explorations add constraint explorations_step_check check (step between 1 and 14);
alter table generations add column sheet jsonb;
create index generations_sheet_idx on generations ((sheet->>'sheet_id')) where sheet is not null;
