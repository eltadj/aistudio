-- Quality control and repairs (M6, ADR 0016). A repair may answer only a part of a clip: one
-- shot, its end, a line. The studio then puts it back in the clip it repairs, and the take
-- shows that clip. `recipe` says how it is put together; `clip_asset_id` is the result.
ALTER TABLE takes
  ADD COLUMN clip_asset_id uuid REFERENCES assets(id),
  ADD COLUMN recipe jsonb;

CREATE INDEX qc_checks_take_idx ON qc_checks (take_id);
CREATE INDEX defects_take_idx ON defects (take_id);
CREATE INDEX repairs_input_idx ON repairs (input_take_id);
CREATE UNIQUE INDEX repairs_output_idx ON repairs (output_take_id) WHERE output_take_id IS NOT NULL;
CREATE INDEX reviews_item_idx ON reviews (item_type, item_id);
