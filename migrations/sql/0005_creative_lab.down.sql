-- Back to 0004. Generations, explorations and draft profiles are dropped; archived entities that
-- share a live slug must be removed first (the old unique constraint covers every row).
alter table cost_ledger drop constraint if exists cost_ledger_generation_id_fkey;

alter table generation_units drop column if exists reference_overrides;
alter table episodes drop column if exists mode;
alter table chat_messages drop column if exists workspace, drop column if exists exploration_id;
alter table reviews drop constraint reviews_item_type_check;
alter table reviews add constraint reviews_item_type_check
  check (item_type in ('take','shot','change_set','capsule_item','episode'));

alter table capsule_items
  drop column if exists scores, drop column if exists source_output_id,
  drop column if exists suggested_tags, drop column if exists attrs;

-- takes get their own provider columns back, filled with placeholders for existing rows.
alter table takes drop constraint takes_operator_check;
alter table takes add constraint takes_operator_check
  check (operator in ('generate','edit','trim_continue','redub','regenerate_shot','regenerate_unit'));
alter table takes
  drop column generation_id,
  add column backend_id text not null default '',
  add column model text not null default '',
  add column provider_job_id text,
  add column request jsonb not null default '{}',
  add column request_hash char(64) not null default '',
  add column attempts int not null default 0,
  add column cost_usd numeric(10,4) not null default 0,
  add column output_asset_id uuid references assets(id),
  add column error jsonb,
  add column submitted_at timestamptz,
  add column finished_at timestamptz;
alter table takes
  alter column backend_id drop default, alter column model drop default,
  alter column request drop default, alter column request_hash drop default;

alter table generations drop constraint if exists generations_source_output_id_fkey;
drop table if exists generation_outputs;
drop table if exists generations;
drop table if exists explorations;
drop table if exists entity_profiles;

drop index if exists entities_lifecycle_idx;
drop index if exists entities_slug_live_idx;
alter table entities add constraint entities_universe_id_slug_key unique (universe_id, slug);
alter table entities
  drop column if exists tags, drop column if exists thumbnail_asset_id,
  drop column if exists created_by, drop column if exists lifecycle;
