-- The montage of an episode, as a person makes it (TM-01, ADR 0026).

-- Number 0 is the draft on the editing table, saved while a person works. The others are the
-- versions they put in use, never edited: the last one is the film of the episode.
CREATE TABLE film_edits (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  episode_id uuid NOT NULL REFERENCES episodes(id),
  number int NOT NULL CHECK (number >= 0),
  content jsonb,                       -- FilmEdit; NULL: the montage the studio makes by itself
  revision int NOT NULL DEFAULT 1 CHECK (revision >= 1),  -- a save from an older one is refused
  created_by text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (episode_id, number)
);
