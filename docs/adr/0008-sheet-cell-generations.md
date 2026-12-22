# 0008 — Planches : une génération par case, choix des cases, contrôle de composition

- Statut : accepté
- Date : 2026-12-21
- Ticket : ST-14

## Contexte

Une planche (vues, expressions, poses) était une seule génération de N images, avec un prompt
qui décrivait les N cases (ADR 0005). Chaque image rendue par le fournisseur contenait donc la
planche entière : le créateur a trouvé six fois la même grille dans ses six vues, chacune
étiquetée « Face », « Dos »… Une case ne pouvait pas être refaite seule, ni remplacée par une
autre image, et rien ne disait qu’une image montrait plusieurs silhouettes ou en recopiait une
autre. Nano Banana 3 produit en outre au plus 4 images par appel (ADR 0007).

## Décision

- **Une génération par case.** `SheetPlanner.create()` écrit une génération d’une image par
  case ; son `sheet` garde la même forme (`sheet_id`, `set`, `label`, `cells`) avec une seule
  case, plus `rank`, l’ordre de la case dans la planche (les générations d’une même transaction
  partagent `created_at`). Le prompt d’une case (`cell_prompt`) ne décrit que cette case et se
  termine par `sheet_single_image` de `config/lab_presets.yaml` (« une seule image, un seul
  personnage, pas de grille… »). L’estimation d’un ensemble est la somme de ses cases.
- **Choix d’une personne.** Nouvelle table `sheet_choices` (migration 0008) : pour une
  exploration, un ensemble et une case, l’image gardée (`output_id`, `chosen_by`, `chosen_at`),
  unique par case. Routes `GET /explorations/{id}/character-sheet/cells`,
  `PUT …/cells/{set}/{cell}` (garder ou remplacer, humain seulement : un jeton d’agent reçoit
  403) et `DELETE …/cells/{set}/{cell}`. Garder une image lui donne les attributs de la case
  (vue, lacet, expression, pose) et l’état `kept`. Régénérer une case = une nouvelle génération
  de cette case seule ; l’image gardée reste en place tant qu’on ne la change pas. (ST-25 :
  l’écran montre la nouvelle en grand et demande laquelle garder ; `DELETE` retire aussi la
  référence que l’image avait donnée au personnage, sauf une ancre.)
- **Contrôle de composition.** À l’arrivée de chaque image de planche, le runner mesure sa
  composition (`studio_core/lab/sheet_checks.py`, image réduite par FFmpeg, sans Pillow) :
  colonnes et lignes de sujets séparés du fond (`grid`, `several`), couleur moyenne et copie
  grise 32x32, comparées aux images de planche antérieures de l’exploration (`duplicate_of`).
  (Révisé par ST-25 : l’empreinte dHash d’origine prenait deux expressions du même visage pour
  des copies.) Le résultat est rangé dans `generation_outputs.scores.composition` et
  renvoyé par l’API (`composition`). Seuils dans `sheet_checks` de `config/lab_presets.yaml`.
  Garder une image suspecte demande une confirmation explicite (409 `cell_check_required`, puis
  `confirm: true`).
- **Anciennes planches.** Une génération dont `sheet.cells` compte plus d’une case est une
  ancienne planche : ses images ne remplissent aucune case, sont montrées à part avec la case
  que leur rang propose, et ne peuvent pas être proposées comme références tant qu’une personne
  ne les a pas gardées pour une case (`PromotionService.promote` refuse sinon). Les données
  existantes ne sont ni modifiées ni supprimées.
- Les références proposées à l’étape 10 sont l’image affichée de chaque case (gardée, sinon la
  plus récente), jamais les anciennes versions.

## Conséquences

Une planche de 13 cases fait 13 appels au lieu de 2 ou 3 : plus lent en file, au même prix
par image. Le `CharacterSheetWorkflow` est inchangé (il lance les générations dans l’ordre et
s’arrête à la pause). L’IR ne change pas ; `GenerationOutputOut.composition`,
`GenerationSheetOut.rank` et les routes des cases sont des ajouts au contrat de l’API (client
régénéré). Le contrôle de composition est une heuristique : il signale, il ne refuse pas.
