-- A vector per image, whatever it is used for (ADR 0009, L2-04).
create table asset_embeddings (
  asset_id uuid not null references assets(id) on delete cascade,
  model text not null,
  embedding vector(1024) not null,
  created_at timestamptz not null default now(),
  primary key (asset_id, model)
);
create index asset_embeddings_vector_idx on asset_embeddings using hnsw (embedding vector_cosine_ops);
