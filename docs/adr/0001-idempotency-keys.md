# 0001 — Table `idempotency_keys` pour l'en-tête `Idempotency-Key`

- Statut : accepté
- Date : 2026-12-18
- Ticket : M1-07

## Contexte

La section 16 du plan impose que toute mutation de l'API accepte un en-tête
`Idempotency-Key`. Le DDL de la section 7 n'a aucun endroit où retenir une clé et la réponse
déjà rendue : sans stockage durable, une requête rejouée (réseau coupé, double clic, reprise
d'un client) recrée un univers ou repropose un change set.

## Décision

Nouvelle table, migration `0002_idempotency_keys` :

```sql
create table idempotency_keys (
  principal text not null,                    -- e-mail de l'appelant
  key text not null check (length(key) between 1 and 255),
  method text not null,
  path text not null,
  request_sha256 char(64) not null,           -- méthode + chemin + corps
  status_code int not null,
  response jsonb not null,
  created_at timestamptz not null default now(),
  primary key (principal, key)
);
create index idempotency_keys_created_idx on idempotency_keys (created_at);
```

La ligne est écrite dans la même transaction que la mutation. Même clé et même requête :
la réponse enregistrée est renvoyée (en-tête `Idempotency-Replayed: true`). Même clé et
requête différente, ou requête concurrente avec la même clé : `409 idempotency_conflict`.
Seules les réponses 2xx sont enregistrées ; une erreur annule la transaction et peut être
rejouée.

## Conséquences

- Une clé est propre à un appelant : deux utilisateurs ne se gênent pas.
- Les lignes s'accumulent ; une purge par `created_at` viendra avec les tâches d'entretien
  (index prévu).
- `ALL_TABLES`, le modèle SQLAlchemy et le test de dérive couvrent la nouvelle table.
