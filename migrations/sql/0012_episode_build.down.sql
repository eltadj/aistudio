ALTER TABLE episodes DROP COLUMN build;
ALTER TABLE generation_units DROP COLUMN launched_key;
DROP INDEX takes_unit_idx;
ALTER TABLE takes DROP COLUMN cache_key;
DROP INDEX generations_episode_idx;
DROP INDEX generations_shot_idx;
ALTER TABLE generations DROP COLUMN shot_id;
