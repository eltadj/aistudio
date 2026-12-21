-- The image a person keeps for each cell of a sheet (ST-14, ADR 0008). A cell is a sheet set
-- and a cell key of an exploration (views.front, expressions.joy...). Regenerating a cell adds
-- generations; the choice stays until a person changes it.
create table sheet_choices (
  id uuid primary key default gen_random_uuid(),
  exploration_id uuid not null references explorations(id) on delete cascade,
  set_key text not null,
  cell_key text not null,
  output_id uuid not null references generation_outputs(id) on delete cascade,
  chosen_by text not null,
  chosen_at timestamptz not null default now(),
  constraint sheet_choices_cell_key unique (exploration_id, set_key, cell_key)
);
