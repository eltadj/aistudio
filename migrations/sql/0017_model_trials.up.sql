-- Each video model filmed on the same few shots, and what the studio may spend on it at night
-- (M9-07, ADR 0020).
CREATE TABLE model_trials (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  backend_id text NOT NULL,
  model text NOT NULL,                 -- the provider's own name: another one is tried again
  canary text NOT NULL,                -- the shot, in config/evals/canaries.yaml
  version int NOT NULL,                -- of that file
  shot_class text NOT NULL,
  generation_id uuid NOT NULL UNIQUE REFERENCES generations(id),
  status text NOT NULL DEFAULT 'filming' CHECK (status IN ('filming', 'judged', 'failed')),
  is_right boolean,                    -- once judged
  answers int NOT NULL DEFAULT 0,      -- the questions Claude answered
  wrong jsonb NOT NULL DEFAULT '[]',   -- what is wrong, in words
  created_by text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  judged_at timestamptz,
  CHECK ((status = 'judged') = (is_right IS NOT NULL))
);
CREATE INDEX model_trials_last_idx ON model_trials (backend_id, canary, created_at DESC);

-- What a person set for the whole studio, from the interface.
CREATE TABLE studio_settings (
  key text PRIMARY KEY,
  value jsonb NOT NULL,
  updated_by text NOT NULL,
  updated_at timestamptz NOT NULL DEFAULT now()
);
