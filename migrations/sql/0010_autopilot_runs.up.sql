-- One conducted run of a guided journey (L2-09, ADR 0012): its limits, what it did, why it
-- stopped. Its spending is what the ledger says of it.
create table autopilot_runs (
  id uuid primary key default gen_random_uuid(),
  universe_id uuid not null references universes(id),
  exploration_id uuid not null references explorations(id) on delete cascade,
  status text not null default 'running'
    constraint autopilot_runs_status_check
    check (status in ('running','paused','stopped','completed','cancelled')),
  envelope jsonb not null,                       -- {budget_usd, max_steps, steps[], stop_on[]}
  steps jsonb not null default '[]',             -- [{key, status, actions, note, generation_ids[]}]
  stop jsonb,                                    -- {reason, step, detail, output_ids[], at}
  accepted text[] not null default '{}',         -- doubts a person answered « continue »
  instruction text not null default '',          -- standing instruction, given while it runs
  created_by text not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  ended_at timestamptz
);
create index autopilot_runs_exploration_idx on autopilot_runs (exploration_id, created_at desc);
create unique index autopilot_runs_open_idx on autopilot_runs (exploration_id)
  where status in ('running','paused','stopped');
create index autopilot_runs_universe_idx on autopilot_runs (universe_id, status);

alter table generations add column autopilot_run_id uuid
  constraint generations_autopilot_run_id_fkey references autopilot_runs(id) on delete set null;
alter table cost_ledger add column autopilot_run_id uuid
  constraint cost_ledger_autopilot_run_id_fkey references autopilot_runs(id) on delete set null;
create index generations_autopilot_idx on generations (autopilot_run_id)
  where autopilot_run_id is not null;
create index cost_ledger_autopilot_idx on cost_ledger (autopilot_run_id)
  where autopilot_run_id is not null;
