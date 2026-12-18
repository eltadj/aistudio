-- ADR 0001: stored responses for the Idempotency-Key header (docs/plan.md, section 16).
create table idempotency_keys (
  principal text not null,
  key text not null check (length(key) between 1 and 255),
  method text not null,
  path text not null,
  request_sha256 char(64) not null,
  status_code int not null,
  response jsonb not null,
  created_at timestamptz not null default now(),
  primary key (principal, key)
);
create index idempotency_keys_created_idx on idempotency_keys (created_at);
