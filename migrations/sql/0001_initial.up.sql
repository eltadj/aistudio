-- Migration 0001 (ticket M0-04): DDL of docs/plan.md, section 7, verbatim.
-- This file is a contract: change it only through a new migration and an ADR.

create extension if not exists vector;
create extension if not exists pgcrypto;

-- ===== Canon =====
create table universes (
  id uuid primary key default gen_random_uuid(),
  slug text unique not null,
  name text not null,
  bible_md text not null default '',
  style jsonb not null default '{}',
  config jsonb not null default '{}',          -- règles de lint (YAML parsé), seuils propres à l'univers
  created_at timestamptz not null default now()
);

create table entities (
  id uuid primary key default gen_random_uuid(),
  universe_id uuid not null references universes(id),
  kind text not null check (kind in ('character','location','prop','outfit','voice','creature','faction')),
  slug text not null,
  name text not null,
  description_short text not null default '',  -- utilisée par la détection (Grounding DINO)
  created_at timestamptz not null default now(),
  unique (universe_id, slug)
);

create table branches (
  universe_id uuid not null references universes(id),
  name text not null,                         -- 'main', 'ep-14'
  base_seq bigint not null default 0,
  status text not null default 'open' check (status in ('open','merged','abandoned')),
  created_at timestamptz not null default now(),
  primary key (universe_id, name)
);

create table change_sets (
  id uuid primary key default gen_random_uuid(),
  universe_id uuid not null references universes(id),
  branch text not null,
  base_seq bigint not null,
  author_kind text not null check (author_kind in ('agent','human','perception')),
  author text not null,
  summary text not null,
  ops jsonb not null,                          -- liste d'événements proposés
  status text not null check (status in ('proposed','invalid','awaiting_approval','approved','applied','rejected','conflicted')),
  validation jsonb not null default '{}',
  created_at timestamptz not null default now(),
  decided_at timestamptz,
  foreign key (universe_id, branch) references branches(universe_id, name)
);

create table events (
  id uuid primary key,                         -- UUIDv7
  seq bigint generated always as identity unique,
  universe_id uuid not null references universes(id),
  branch text not null,
  type text not null,
  subject_id uuid references entities(id),
  story_pos bigint not null,
  payload jsonb not null,
  source jsonb not null,                       -- {"kind":"script|human|agent|perception","ref":"..."}
  change_set_id uuid references change_sets(id),
  decided_at timestamptz not null default now(),
  superseded_by uuid references events(id),
  foreign key (universe_id, branch) references branches(universe_id, name)
);
create index events_subject_idx on events (universe_id, branch, subject_id, story_pos);
create index events_type_idx on events (universe_id, type);
create index events_payload_idx on events using gin (payload jsonb_path_ops);

create table entity_state_snapshots (
  universe_id uuid not null,
  branch text not null,
  entity_id uuid not null references entities(id),
  story_pos bigint not null,
  last_seq bigint not null,
  state jsonb not null,
  primary key (universe_id, branch, entity_id, story_pos)
);

-- ===== Stockage =====
create table assets (
  id uuid primary key default gen_random_uuid(),
  sha256 char(64) unique not null,
  kind text not null check (kind in ('image','video','audio','mesh','splat','text','json','timeline')),
  mime text not null,
  bytes bigint not null,
  width int, height int, duration_ms int, fps numeric(6,3),
  storage_key text not null,                   -- cas/sha256/ab/cd/<sha256>.<ext>
  meta jsonb not null default '{}',
  created_at timestamptz not null default now()
);

create table capsule_items (
  id uuid primary key default gen_random_uuid(),
  entity_id uuid not null references entities(id),
  asset_id uuid not null references assets(id),
  role text not null check (role in ('anchor','view','expression','outfit','detail','motion','voice','negative','style','plate')),
  tags text[] not null default '{}',
  view_yaw smallint, view_pitch smallint,      -- degrés, pour nearest_views
  outfit_slug text,
  is_anchor boolean not null default false,
  status text not null default 'candidate' check (status in ('candidate','approved','retired')),
  embedding vector(1024),
  embedding_model text,
  approved_at timestamptz,
  created_at timestamptz not null default now()
);
create index capsule_embedding_idx on capsule_items using hnsw (embedding vector_cosine_ops);

create table stages (
  id uuid primary key default gen_random_uuid(),
  location_entity_id uuid not null references entities(id),
  version int not null default 1,
  scene_asset_id uuid references assets(id),   -- glTF
  marks jsonb not null default '[]',           -- [{name, x, y, z}]
  cameras jsonb not null default '[]',         -- [{id, shot_id, position, target, lens_mm}]
  lights jsonb not null default '[]',
  meters_per_unit numeric not null default 1,
  unique (location_entity_id, version)
);

-- ===== Production =====
create table series (
  id uuid primary key default gen_random_uuid(),
  universe_id uuid not null references universes(id),
  slug text not null, name text not null,
  format jsonb not null default '{"aspect":"9:16","target_seconds":45}',
  unique (universe_id, slug)
);

create table episodes (
  id uuid primary key default gen_random_uuid(),
  series_id uuid not null references series(id),
  number int not null,
  title text not null default '',
  branch text not null,
  status text not null default 'draft' check (status in ('draft','planning','script_review','blocking','animatic_review','generating','paused_budget','final_review','publishing','published','abandoned')),
  intent text not null default '',
  story_ir jsonb,
  budget_usd numeric(10,2) not null default 50,
  spent_usd numeric(10,2) not null default 0,
  reserved_usd numeric(10,2) not null default 0,
  workflow_id text,
  created_at timestamptz not null default now(),
  published_at timestamptz,
  unique (series_id, number)
);

create table shots (
  id uuid primary key default gen_random_uuid(),
  episode_id uuid not null references episodes(id) on delete cascade,
  key text not null,                           -- 'ep14.sh04'
  ordinal int not null,
  ir_version int not null default 1,
  shot_ir jsonb not null,
  status text not null default 'planned' check (status in ('planned','blocked','animatic_ok','generating','candidate','needs_review','approved','rejected')),
  approved_take_id uuid,
  unique (episode_id, ordinal), unique (episode_id, key)
);

create table generation_units (
  id uuid primary key default gen_random_uuid(),
  episode_id uuid not null references episodes(id) on delete cascade,
  key text not null,                           -- 'ep14.uA'
  shot_ids uuid[] not null,
  backend_id text not null,
  unit_ir jsonb not null,
  reference_package jsonb not null,
  cache_key char(64) not null,
  status text not null default 'pending',
  unique (episode_id, key)
);

create table takes (
  id uuid primary key default gen_random_uuid(),
  unit_id uuid not null references generation_units(id) on delete cascade,
  parent_take_id uuid references takes(id),
  operator text not null default 'generate' check (operator in ('generate','edit','trim_continue','redub','regenerate_shot','regenerate_unit')),
  repair_depth int not null default 0,
  backend_id text not null,
  model text not null,
  provider_job_id text,
  request jsonb not null,
  request_hash char(64) not null,
  status text not null default 'queued',      -- voir section 13
  attempts int not null default 0,
  cost_usd numeric(10,4) not null default 0,
  output_asset_id uuid references assets(id),
  take_confidence real,
  error jsonb,
  created_at timestamptz not null default now(),
  submitted_at timestamptz, finished_at timestamptz
);
create index takes_status_idx on takes (status);
alter table shots add foreign key (approved_take_id) references takes(id);

create table qc_checks (
  id uuid primary key default gen_random_uuid(),
  take_id uuid not null references takes(id) on delete cascade,
  shot_id uuid references shots(id),
  check_type text not null,                    -- identity, predicate, dialogue, speaker, intent, duration
  entity_id uuid references entities(id),
  predicate_id text,
  score real, passed boolean,
  t_start_ms int, t_end_ms int,
  details jsonb not null default '{}',
  created_at timestamptz not null default now()
);

create table defects (
  id uuid primary key default gen_random_uuid(),
  take_id uuid not null references takes(id) on delete cascade,
  shot_id uuid references shots(id),
  code text not null,
  severity text not null check (severity in ('low','medium','high','blocker')),
  confidence real not null,
  t_start_ms int not null, t_end_ms int not null,
  description text not null,
  evidence jsonb not null default '{}',
  origin text not null default 'perception' check (origin in ('perception','human')),
  status text not null default 'open' check (status in ('open','repairing','fixed','accepted','wontfix'))
);

create table repairs (
  id uuid primary key default gen_random_uuid(),
  defect_ids uuid[] not null,
  operator text not null,
  instruction text not null default '',
  input_take_id uuid not null references takes(id),
  output_take_id uuid references takes(id),
  predicted_success real,
  succeeded boolean,
  cost_usd numeric(10,4) not null default 0,
  created_at timestamptz not null default now()
);

create table reviews (
  id uuid primary key default gen_random_uuid(),
  item_type text not null check (item_type in ('take','shot','change_set','capsule_item','episode')),
  item_id uuid not null,
  verdict text not null check (verdict in ('accept','reject','fix')),
  reasons text[] not null default '{}',
  note text,
  note_anchor jsonb,                           -- {t_ms, x, y}
  was_audit boolean not null default false,
  reviewer text not null,
  created_at timestamptz not null default now()
);

-- ===== Lignage, coûts, évaluations =====
create table artifacts (
  cache_key char(64) primary key,
  kind text not null,
  inputs jsonb not null,
  asset_id uuid references assets(id),
  created_at timestamptz not null default now()
);
create table artifact_edges (
  parent_key char(64) not null references artifacts(cache_key),
  child_key char(64) not null references artifacts(cache_key),
  primary key (parent_key, child_key)
);

create table cost_ledger (
  id uuid primary key default gen_random_uuid(),
  episode_id uuid references episodes(id),
  take_id uuid references takes(id),
  provider text not null,
  kind text not null check (kind in ('reservation','settlement','release')),
  units numeric not null, unit text not null,  -- secondes, images, tokens
  usd numeric(10,4) not null,
  created_at timestamptz not null default now()
);

create table model_evals (
  backend_id text not null,
  shot_class text not null,                    -- 'cu_single', 'ms_two_chars', 'ws_location'
  metric text not null,                        -- 'first_pass_accept', 'identity_mean'
  value real not null, n int not null,
  updated_at timestamptz not null default now(),
  primary key (backend_id, shot_class, metric)
);

create table chat_messages (
  id uuid primary key default gen_random_uuid(),
  universe_id uuid not null references universes(id),
  episode_id uuid references episodes(id),
  role text not null check (role in ('user','assistant','tool')),
  content jsonb not null,
  selection jsonb,
  created_at timestamptz not null default now()
);
