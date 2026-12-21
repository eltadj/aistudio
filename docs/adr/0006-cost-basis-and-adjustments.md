# 0006 — Tarifs datés, base d’un coût et écritures d’ajustement

- Statut : accepté
- Date : 2026-12-21
- Ticket : ST-12

## Contexte

Les premiers tests réels ont montré des coûts faux : 0,04 $ comptés par image Muse Image 2
(fal facture 0,01 $) et 0,16 $/s par vidéo Muse Video 2 (fal : 0,08 $/s). Le prix était un
champ `cost_usd_per_*` de `capabilities.yaml`, commun à toutes les routes d’un modèle, et le
registre `cost_ledger` (ADR 0003) ne disait pas sur quoi reposait un montant réglé : une
estimation interne passait pour un coût réel. Corriger l’historique en réécrivant les lignes
falsifierait le registre, ce que le créateur exclut.

## Décision

**Tarifs.** `config/pricing.yaml` porte, par back end (route fal ou Meta comprise), l’unité
facturée (`second`, `image`, `1k_chars`, `token`), l’endpoint du fournisseur et une liste de
tarifs datés (`from`, `until`), de nature `list`, `promotion` ou `unconfirmed`, avec leur
source et la date de vérification. Une promotion en cours l’emporte. Les modèles au jeton
(Nano Banana 3) ont trois prix (entrée, sortie texte, sortie image) et un bloc `estimate`
(jetons par résolution, par image d’entrée, de réflexion, marge). `capabilities.yaml` refuse
désormais un champ de coût sur un back end réel : un prix vit à un seul endroit.
L’estimation reste locale (aucun appel réseau à chaque devis) ; « Vérifier les tarifs »
compare `pricing.yaml` à l’API de tarifs de fal (`GET /v1/models/pricing`).

**Base d’un montant.** Migration `0007_cost_basis` :

```sql
alter table cost_ledger
  add column basis text not null default 'estimate'
    check (basis in ('estimate','provider','fake','repricing','reconciliation')),
  add column note text not null default '',
  add column provider_request_id text,
  add column corrects_id uuid references cost_ledger(id);
-- kind gagne 'adjustment' ; un ajustement n’a pas de réservation mais corrige un règlement
check ((kind in ('reservation','adjustment')) = (reservation_id is null));
check ((kind = 'adjustment') = (corrects_id is not null));
check (usd >= 0 or kind = 'adjustment');
create unique index cost_ledger_adjustment_idx on cost_ledger (corrects_id, basis)
  where corrects_id is not null;
alter table generations add column billing jsonb;
```

Les lignes existantes prennent `fake` (fournisseur `fake.*`) ou `estimate`. Un règlement vaut
`provider` quand le fournisseur a donné le montant (`usage.cost` de Nano Banana 3, gardé dans
`generations.billing` avec l’identifiant de requête `x-fal-request-id`), sinon `estimate`.

**Corrections.** Une erreur passée se corrige par une ligne `adjustment` signée, datée,
motivée (`note` obligatoire) et liée au règlement corrigé, jamais en modifiant ou supprimant
une ligne. Deux sources : `repricing` (le tarif appliqué à l’époque était faux ; recalcul
avec le tarif en vigueur le jour du règlement) et `reconciliation` (écart avec les événements
de facturation fal, rapprochés par identifiant de requête). Au plus un ajustement par
règlement et par source : rejouer une correction ne compte rien deux fois. Seule une personne
applique une correction (un jeton d’agent reçoit 403).

## Conséquences

Dépensé = règlements + ajustements. Le plafond quotidien compte un ajustement le jour du
règlement qu’il corrige. `generations.cost_usd` et le cache des épisodes suivent les
ajustements. La page Coûts montre estimé, réservé, dépensé et la part confirmée par le
fournisseur, par modèle, personnage ou lieu, exploration, épisode et jour. Le rapprochement
demande une clé fal autorisée à lire la facturation (`billing:usage:read`, préréglage
BILLING ou FULL) ; sans elle, l’écran l’explique et rien n’est écrit. La migration
descendante supprime les ajustements et rend les contraintes de l’ADR 0003.
