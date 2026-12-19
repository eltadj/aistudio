# 0005 — `explorations.step` et `generations.sheet` : reprendre un parcours, suivre une planche

- Statut : accepté
- Date : 2026-12-19
- Ticket : L1-07

## Contexte

Le parcours guidé S5 (section 17.7) doit rouvrir la bonne étape quand on le quitte puis le
reprend depuis l'accueil : le DDL de la section 7 n'a aucune colonne pour s'en souvenir.

`CharacterSheetWorkflow` (section 12) lance une génération par ensemble (vues, expressions,
poses) et les sorties doivent recevoir les `attrs` connues par construction (angle,
expression, préréglage). Une génération ne dit pas à quelle planche ni à quel ensemble elle
appartient, ni quelle case porte chaque sortie : la spec (`GenerationSpec`, contrat IR) ne
contient que ce que le fournisseur reçoit.

## Décision

Migration `0006_lab_journey` :

```sql
alter table explorations add column step smallint
  check (step between 1 and 14);           -- étape du parcours S5 à rouvrir (null : hors parcours)
alter table generations add column sheet jsonb;
  -- planche : {sheet_id, set, cells: [{key, label, attrs}]}, la case i donne ses attrs à la sortie i
create index generations_sheet_idx on generations ((sheet->>'sheet_id')) where sheet is not null;
```

Les cases sont figées au lancement (une modification de `config/lab_presets.yaml` ne change
pas une planche en cours). L'activité qui copie les sorties écrit `attrs` = celles de la case
de même rang, à la création de la ligne.

## Conséquences

`ExplorationOut.step`, `ExplorationPatch.step` ; `GenerationOut.sheet`. Le fil de la galerie
regroupe les générations d'une planche par `sheet_id`. Pas de table `character_sheets` : l'état
d'une planche se lit sur ses générations, et le workflow porte la pause et l'annulation.
