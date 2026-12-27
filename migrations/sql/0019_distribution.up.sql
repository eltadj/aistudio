-- A published episode sent to the networks (D-01, ADR 0025).

-- The accounts connected at the services that publish. Never a token: the service keeps them.
CREATE TABLE distribution_accounts (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  network text NOT NULL CHECK (network IN ('tiktok', 'instagram', 'youtube', 'facebook', 'x')),
  provider text NOT NULL,              -- the service, in config/distribution.yaml
  external_id text NOT NULL,           -- its own id of the account
  name text NOT NULL,                  -- as the network shows it
  url text,
  state text NOT NULL DEFAULT 'connected'
    CHECK (state IN ('connected', 'reconnect', 'blocked', 'gone')),  -- gone: no longer listed
  detail jsonb NOT NULL DEFAULT '{}',  -- what the service says of it (said, long_videos)
  checked_at timestamptz NOT NULL DEFAULT now(),
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (provider, external_id)
);

-- One line per episode, exact file and account: asking twice falls on the same one. The same
-- file sent again to the same account is another round, asked for on purpose.
CREATE TABLE publications (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  universe_id uuid NOT NULL REFERENCES universes(id),
  episode_id uuid NOT NULL REFERENCES episodes(id),
  account_id uuid NOT NULL REFERENCES distribution_accounts(id),
  file_key text NOT NULL,              -- which file of the episode (direct, clean, wide…)
  asset_id uuid NOT NULL REFERENCES assets(id),
  file_sha256 char(64) NOT NULL,
  round int NOT NULL DEFAULT 1 CHECK (round >= 1),
  title text NOT NULL DEFAULT '',
  body text NOT NULL DEFAULT '',
  settings jsonb NOT NULL DEFAULT '{}',  -- tags, visibility, declarations, the thumbnail's moment
  thumbnail_asset_id uuid REFERENCES assets(id),
  due_at timestamptz,                  -- NULL: as soon as it is confirmed
  state text NOT NULL DEFAULT 'draft' CHECK (state IN
    ('draft', 'scheduled', 'sending', 'sent', 'published', 'failed', 'attention', 'cancelled')),
  attempt int NOT NULL DEFAULT 1 CHECK (attempt >= 1),
  key text NOT NULL UNIQUE,            -- what the service gets against duplicates, per attempt
  external_ref text,                   -- the post, at the service
  url text,                            -- the post, on the network
  problem jsonb,                       -- why it stopped: code, message, hint
  confirmed_by text,                   -- who said yes, and to what exactly
  confirmed_at timestamptz,
  confirmed_hash char(64),
  sent_at timestamptz,
  published_at timestamptz,
  created_by text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (episode_id, account_id, file_sha256, round),
  CHECK (state IN ('draft', 'cancelled') OR confirmed_hash IS NOT NULL)
);
CREATE INDEX publications_episode_idx ON publications (episode_id, created_at);
CREATE INDEX publications_state_idx ON publications (state, due_at);
CREATE INDEX publications_ref_idx ON publications (external_ref);

-- What was asked, answered and decided, only ever added to. A message of a service carries its
-- own id: received twice, it counts once.
CREATE TABLE publication_events (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  publication_id uuid REFERENCES publications(id),  -- NULL: about the accounts
  kind text NOT NULL CHECK (kind IN ('decision', 'exchange', 'message', 'state')),
  provider text,
  external_id text,
  actor text NOT NULL,
  data jsonb NOT NULL DEFAULT '{}',    -- never a key, never a signed address
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (provider, external_id)
);
CREATE INDEX publication_events_publication_idx ON publication_events (publication_id, id);
CREATE INDEX publication_events_provider_idx ON publication_events (provider, id DESC);

-- What the distribution costs (the words Claude writes) names its episode without drawing on its
-- budget: a published episode is paid for.
ALTER TABLE cost_ledger DROP CONSTRAINT cost_ledger_scope_check;
ALTER TABLE cost_ledger ADD CONSTRAINT cost_ledger_scope_check
  CHECK (scope IN ('episode', 'lab', 'system', 'distribution'));
