-- Filters a person keeps under a name (L2-11, ADR 0013), and the entities a prompt mentions.
create table saved_filters (
  id uuid primary key default gen_random_uuid(),
  universe_id uuid not null references universes(id) on delete cascade,
  screen text not null default 'gallery'
    constraint saved_filters_screen_check check (screen in ('gallery')),
  name text not null
    constraint saved_filters_name_check check (length(btrim(name)) between 1 and 80),
  filters jsonb not null,                        -- what the screen asks its list with
  created_by text not null,
  created_at timestamptz not null default now(),
  constraint saved_filters_name_key unique (universe_id, screen, name)
);
create index generations_mentions_idx on generations using gin (prompt_doc jsonb_path_ops);
