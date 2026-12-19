-- Creative Lab and unified generations (docs/plan.md section 7, revision 2; ADR 0004; L1-01).
-- takes, explorations and generations hold no rows yet: nothing to move.

-- ===== Drafts: same table, same id from the first sketch to canon =====
alter table entities
  add column lifecycle text not null default 'canonical'
    check (lifecycle in ('draft','candidate','approved','canonical','archived')),
  add column created_by text not null default 'system',
  add column thumbnail_asset_id uuid references assets(id),
  add column tags text[] not null default '{}';
alter table entities drop constraint entities_universe_id_slug_key;
create unique index entities_slug_live_idx on entities (universe_id, slug) where lifecycle <> 'archived';
create index entities_lifecycle_idx on entities (universe_id, lifecycle, kind);

create table entity_profiles (
  id uuid primary key default gen_random_uuid(),
  entity_id uuid not null references entities(id),
  revision int not null,
  profile jsonb not null,
  source text not null,
  created_at timestamptz not null default now(),
  unique (entity_id, revision)
);

-- ===== Creative Lab =====
create table explorations (
  id uuid primary key default gen_random_uuid(),
  universe_id uuid not null references universes(id),
  kind text not null check (kind in ('character','location','prop','outfit','voice','scene','style','free')),
  title text not null,
  entity_id uuid references entities(id),
  brief jsonb not null default '{}',
  pinned_refs jsonb not null default '[]',
  mode text not null default 'copilot' check (mode in ('director','copilot','autopilot')),
  envelope jsonb,
  status text not null default 'active' check (status in ('active','archived')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

-- ===== One generation = one provider call, Lab or production =====
create table generations (
  id uuid primary key default gen_random_uuid(),
  universe_id uuid not null references universes(id),
  exploration_id uuid references explorations(id),
  episode_id uuid references episodes(id),
  media text not null check (media in ('image','video','audio')),
  operator text not null check (operator in ('generate','edit','continue','variation','tts','voice_design','upscale')),
  backend_id text not null,
  model text not null,
  spec jsonb not null,
  prompt_doc jsonb,
  request jsonb,
  request_hash char(64),
  provider_job_id text,
  status text not null default 'queued'
    check (status in ('queued','submitted','running','completed','failed','cancelled','budget_blocked')),
  attempts int not null default 0,
  estimated_usd numeric(10,4) not null default 0,
  cost_usd numeric(10,4) not null default 0,
  error jsonb,
  parent_generation_id uuid references generations(id),
  source_output_id uuid,
  region jsonb,
  instruction text not null default '',
  mode text not null default 'copilot',
  created_by text not null,
  created_at timestamptz not null default now(),
  submitted_at timestamptz, finished_at timestamptz
);
create index generations_feed_idx on generations (universe_id, created_at desc);
create index generations_exploration_idx on generations (exploration_id, created_at desc);
create index generations_status_idx on generations (status);

create table generation_outputs (
  id uuid primary key default gen_random_uuid(),
  generation_id uuid not null references generations(id) on delete cascade,
  index smallint not null,
  asset_id uuid not null references assets(id),
  state text not null default 'new' check (state in ('new','kept','rejected')),
  rating smallint check (rating between 1 and 5),
  tags text[] not null default '{}',
  suggested_tags text[] not null default '{}',
  attrs jsonb not null default '{}',
  scores jsonb not null default '{}',
  note text,
  created_at timestamptz not null default now(),
  unique (generation_id, index)
);
alter table generations add constraint generations_source_output_id_fkey
  foreign key (source_output_id) references generation_outputs(id);

-- ===== A take = the production view of a generation =====
alter table takes
  add column generation_id uuid unique references generations(id),
  drop column backend_id, drop column model, drop column provider_job_id,
  drop column request, drop column request_hash, drop column attempts,
  drop column cost_usd, drop column output_asset_id, drop column error,
  drop column submitted_at, drop column finished_at;
alter table takes alter column generation_id set not null;
alter table takes drop constraint takes_operator_check;
alter table takes add constraint takes_operator_check
  check (operator in ('generate','edit','trim_continue','redub','regenerate_shot','regenerate_unit','adopt'));

-- ===== References: structured metadata, suggested tags, provenance =====
alter table capsule_items
  add column attrs jsonb not null default '{}',
  add column suggested_tags text[] not null default '{}',
  add column source_output_id uuid references generation_outputs(id),
  add column scores jsonb not null default '{}';

-- ===== Review, chat, modes, overrides =====
alter table reviews drop constraint reviews_item_type_check;
alter table reviews add constraint reviews_item_type_check
  check (item_type in ('take','shot','change_set','capsule_item','episode','generation_output'));
alter table chat_messages
  add column exploration_id uuid references explorations(id),
  add column workspace text not null default 'production' check (workspace in ('lab','world','production'));
alter table episodes add column mode text not null default 'copilot'
  check (mode in ('director','copilot','autopilot'));
alter table generation_units add column reference_overrides jsonb not null default '[]';

-- ===== Costs: generation_id and scope came with 0004 (M3-10); its foreign key comes here =====
alter table cost_ledger add constraint cost_ledger_generation_id_fkey
  foreign key (generation_id) references generations(id);
