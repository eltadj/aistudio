-- Making an episode (M5, ADR 0014).

-- Which shot a generation was made for: a key image, a temporary voice.
ALTER TABLE generations ADD COLUMN shot_id uuid REFERENCES shots (id) ON DELETE SET NULL;
CREATE INDEX generations_shot_idx ON generations (shot_id) WHERE shot_id IS NOT NULL;
CREATE INDEX generations_episode_idx ON generations (episode_id, created_at DESC)
  WHERE episode_id IS NOT NULL;

-- The clip a take was made for, as it was then: another key, and the take is an older version.
ALTER TABLE takes ADD COLUMN cache_key text NOT NULL DEFAULT '';
CREATE INDEX takes_unit_idx ON takes (unit_id, created_at DESC);

-- The key a person launched a clip with (the price they saw): another key has to be launched
-- again. A clip that carries on from another waits with it until that one is approved.
ALTER TABLE generation_units ADD COLUMN launched_key text NOT NULL DEFAULT '';

-- Whether the making is paused, the notes of the gates, what stopped it.
ALTER TABLE episodes ADD COLUMN build jsonb NOT NULL DEFAULT '{}';
