-- How the video model of a clip works for it (its definition…): a clip already filmed keeps the
-- settings it was asked with when a person changes those of the studio (ST-51, ADR 0024).
ALTER TABLE generation_units ADD COLUMN manner jsonb NOT NULL DEFAULT '{}';
