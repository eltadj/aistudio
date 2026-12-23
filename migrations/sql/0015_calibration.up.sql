-- How sure to be of a clip, learned from the decisions of a person (M9-05, ADR 0019).
-- `takes.raw_confidence`: what the quality control said; `take_confidence`: the same once
-- corrected by the curve in force, which is the last row of `calibrations` when it is active.
ALTER TABLE takes ADD COLUMN raw_confidence real;
UPDATE takes SET raw_confidence = take_confidence;

CREATE TABLE calibrations (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT now(),
  decisions int NOT NULL,              -- the clips it learned from
  until timestamptz NOT NULL,          -- the last of these decisions
  points jsonb NOT NULL,               -- [[said, corrected], ...], never going down
  error_before real NOT NULL,          -- expected calibration error of what was said
  error_after real NOT NULL,           -- the same once corrected, on clips it had not seen
  bins jsonb NOT NULL,                 -- {before, after}: [{said, kept, n}]
  active boolean NOT NULL              -- it says better than nothing at all
);
CREATE INDEX calibrations_last_idx ON calibrations (created_at DESC);
