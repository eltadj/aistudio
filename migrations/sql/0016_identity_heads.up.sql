-- Telling the characters of a universe apart, learned from kept clips (M9-04, ADR 0019).
-- `identity_figures`: somebody recognised at a moment of a clip, as the embedder saw them.
CREATE TABLE identity_figures (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  take_id uuid NOT NULL REFERENCES takes(id) ON DELETE CASCADE,
  entity_id uuid NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
  at_ms int NOT NULL,
  model text NOT NULL,
  vector vector(1024) NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (take_id, entity_id, at_ms)
);
CREATE INDEX identity_figures_entity_idx ON identity_figures (entity_id, model);

-- `identity_heads`: the lessons of each universe; the last one is in force when it is active.
CREATE TABLE identity_heads (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  universe_id uuid NOT NULL REFERENCES universes(id) ON DELETE CASCADE,
  model text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  figures int NOT NULL,                -- learned from
  measured_on int NOT NULL,            -- of clips it had not seen
  kept int NOT NULL,                   -- the rows of the matrix
  weights bytea NOT NULL,              -- kept x 1024, little-endian float32
  scale jsonb NOT NULL,                -- [[likeness in the head, likeness told], ...], rising
  gap_before real NOT NULL,            -- how far « them » is from « somebody else », in spreads
  gap_after real NOT NULL,
  mistakes_before real NOT NULL,       -- the part taken for somebody else
  mistakes_after real NOT NULL,
  active boolean NOT NULL              -- it tells them apart better than the vectors alone
);
CREATE INDEX identity_heads_last_idx ON identity_heads (universe_id, model, created_at DESC);
