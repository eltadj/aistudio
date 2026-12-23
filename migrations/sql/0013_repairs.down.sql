DROP INDEX reviews_item_idx;
DROP INDEX repairs_output_idx;
DROP INDEX repairs_input_idx;
DROP INDEX defects_take_idx;
DROP INDEX qc_checks_take_idx;
ALTER TABLE takes DROP COLUMN recipe, DROP COLUMN clip_asset_id;
