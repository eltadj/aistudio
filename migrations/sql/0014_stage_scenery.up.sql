-- The stage of a place (M9-01, ADR 0018): its grey model is data a person edits, in metres:
-- {room: {width, depth, height, walls}, blocks: [{id, name, shape, x, y, z, width, height, depth,
-- turn_deg}]}. A glTF model may still come from `scene_asset_id`.
ALTER TABLE stages ADD COLUMN scenery jsonb NOT NULL DEFAULT '{}';
