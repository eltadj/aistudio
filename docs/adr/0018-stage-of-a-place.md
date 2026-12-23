# 0018 — Le plateau 3D d’un lieu

- Statut : accepté
- Date : 2026-12-23
- Tickets : M9-01, M9-02, M9-03

## Contexte

Le plan (section 17.12) prévoit un modèle gris du lieu, des repères, des caméras et des plaques de point de
vue. La table `stages` existait depuis la première migration, avec un modèle glTF (`scene_asset_id`), des
marques et des caméras. Il manquait : comment une personne qui n’a pas de modèle 3D construit ce plateau, ce
qu’une plaque montre exactement, et ce que le reste du studio en lit.

## Décision

1. **Le décor est une donnée, pas un fichier.** Migration `0014` : `stages.scenery` (jsonb) contient une
   pièce (largeur, profondeur, hauteur, murs) et des volumes gris nommés. Un modèle glTF importé reste
   possible plus tard dans `scene_asset_id`. Les objets sont typés dans `studio_core/stages/model.py`.
2. **Un plateau par lieu, modifié sur place.** `version` reste à 1. Ce n’est pas un fait de l’histoire :
   rien n’y passe par le registre du canon (règle 3), et aucun ticket ne demande d’en garder l’historique.
3. **La géométrie est écrite deux fois et vérifiée par la même table de cas.** Le navigateur dessine
   (three.js, `apps/web/lib/stage-3d.ts`), le serveur calcule où tombe chaque personnage
   (`studio_core/stages/geometry.py`). `tests/fixtures/stage-views.json` est lu par les deux suites.
   Une focale est celle d’un capteur 24 × 36 tenu comme l’image : 36 mm sur le grand côté.
4. **Une vue est donnée au plan par une personne** (« Utiliser cette vue »), pas à chaque mouvement :
   donner une vue change l’image clé du plan, donc ce qui est à refaire. `plate` garde l’image, la clé de ce
   qui l’a produite et la place de chacun ce jour-là. Si le plateau bouge ensuite, l’écran le dit, et le
   plan garde la vue que la personne a choisie.
5. **La plaque compose, elle ne décrit rien.** Elle part avec l’image clé du plan, rôle `location_plate`,
   sans entité, et le prompt dit de n’en prendre que le cadrage et les places. L’image clé est la plaque
   « restylée » ; le clip est composé sur l’image clé, ou sur la plaque tant qu’il n’y en a pas.
6. **Le plan prend de la caméra** son objectif, sa hauteur et son cadrage (`stage_camera_id`). Changer le
   cadrage à la main dans le storyboard détache la caméra : une seule des deux sources commande.
7. **Déplacer se fait en glissant sur le sol**, et par des champs en mètres, plutôt qu’avec les flèches de
   `TransformControls` : un geste que tout le monde connaît, et un équivalent au clavier.
8. **Ce que la caméra voit devient le contrat du plan** (M9-03) : `at_mark` pour chacun, `left_of` entre deux
   voisins séparés d’au moins `stage.apart` de la largeur. Le prompt de l’image clé et celui du clip le
   disent ; le contrôle qualité le vérifie sur l’ouverture du plan, par le suivi des silhouettes quand il
   est configuré, sinon par une question au juge. Une erreur est un seul défaut `SPATIAL_MISMATCH`, même
   si trois vérifications la voient. Quelqu’un qu’on déplace ensuite ne doit plus rien à l’ancienne vue.

## Conséquences

- `ShotIR` ne change pas : `Placement.mark` et `CameraSpec.stage_camera_id` existaient.
- Les repères d’un lieu sont donnés à Claude quand il écrit le découpage : il place chacun sur l’un d’eux.
- three.js et React Three Fiber ne se chargent que sur cet écran.
