# 0003 — `cost_ledger.reservation_id` : relier un règlement à sa réservation

- Statut : accepté
- Date : 2026-12-19
- Ticket : M3-02

## Contexte

La section 10 demande `reserve(episode_id, estimated_cost)` avant chaque appel payant, puis
`settle(reservation_id, actual_cost)` dans `cost_ledger`. Le DDL de la section 7 n'a aucune
colonne pour dire quelle réservation un règlement ou une libération clôt : impossible de
savoir quelles réservations sont encore en cours, donc de calculer `spent + reserved`
exactement, ni de rendre `settle` idempotent (une activité Temporal peut être rejouée).

## Décision

Migration `0003_cost_ledger_reservations` :

```sql
alter table cost_ledger add column reservation_id uuid references cost_ledger(id);
alter table cost_ledger add constraint cost_ledger_reservation_link_check
  check ((kind = 'reservation') = (reservation_id is null));
alter table cost_ledger add constraint cost_ledger_usd_check check (usd >= 0);
create unique index cost_ledger_closing_idx on cost_ledger (reservation_id)
  where reservation_id is not null;
create index cost_ledger_episode_idx on cost_ledger (episode_id, kind);
create index cost_ledger_created_idx on cost_ledger (created_at);
```

Une réservation est « en cours » tant qu'aucune ligne `settlement` ou `release` ne la
référence ; il y en a au plus une. `usd` d'un règlement = coût réel ; d'une libération =
montant rendu. Les totaux font foi depuis `cost_ledger` ; `episodes.spent_usd` et
`episodes.reserved_usd` en sont une copie arrondie au centime, recalculée sous verrou.

## Conséquences

Le plafond quotidien compte les règlements du jour (fuseau de `config/budgets.yaml`) plus
toutes les réservations en cours. Un second `settle` renvoie le premier règlement ; un
`settle` après `release` (ou l'inverse) est refusé (`invalid_state_transition`).
