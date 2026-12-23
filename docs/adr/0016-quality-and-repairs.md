# 0016 — Contrôle qualité et réparation des clips

- Statut : accepté
- Date : 2026-12-23
- Tickets : M6-01 à M6-07

## Contexte

Le plan (section 15) décrit la relecture automatique de chaque prise : coupes, identités, juge visuel,
dialogues, puis un verdict et une réparation ciblée. Il suppose un GPU (Grounding DINO, SAM 2, DINOv2,
WhisperX) et OpenCV. Le studio en ligne n’a que Claude, fal et un petit worker. Le DDL du plan décrit
`qc_checks`, `defects` et `repairs`, mais rien pour une réparation qui ne refait qu’un morceau de clip.

## Décision

1. **Chaque contrôle est facultatif, son absence se dit.** FFmpeg trouve les coupes (gratuit, sur le
   worker), Scribe v2 donne les mots, Claude répond à des questions sur quelques images à côté des
   références officielles, le GPU mesure qui est qui quand il est branché. Ce qui n’a pas pu être vérifié
   est une ligne `qc_checks` (`missing`, avec sa raison) et s’affiche ; aucun score n’est inventé. Sans
   Claude, la confiance est inconnue et une personne décide.
2. **Le contrat du clip devient des questions.** Une par prédicat des plans, plus l’identité, les corps
   échangés, le style, l’intention et les défauts visibles. « Oui » veut dire que le clip est juste. Une
   seule demande par clip, comprise dans son prix ; les mêmes images et les mêmes questions ne se
   paient pas deux fois.
3. **Les coupes s’alignent par programmation dynamique** sur les plans demandés. Le montage suit les
   coupes mesurées, plus celles qu’on espérait.
4. **Pas de SAM 2.** Pour dire qui est à l’écran, une boîte par figure suffit : Grounding DINO, un
   chaînage par recouvrement et DINOv2 sur chaque découpe, puis l’assignation hongroise.
5. **Une réparation ne change jamais une prise** : elle en fait une autre, liée à la première
   (`parent_take_id`), relue comme n’importe quel clip. Quand elle ne refait qu’un morceau (un plan, une
   fin, une réplique), une recette (`takes.recipe`) dit comment FFmpeg le remet dans le clip d’origine, et
   la prise montre le résultat (`takes.clip_asset_id`). C’est la seule extension du DDL.
6. **Le planificateur chiffre sur les demandes exactes**, trie par chances de réussite rapportées au
   prix, et apprend des réparations passées (`repairs.succeeded`) après dix essais.
7. **Qui décide.** Director et Copilot : toute prise attend une personne, avec les défauts trouvés et les
   réparations proposées. Autopilot : un défaut sûr et grave lance la meilleure réparation, dans la limite
   de profondeur, de nombre et de budget, puis passe la main ; un clip sûr à 85 % est gardé, sauf un sur
   dix qu’une personne regarde quand même (`reviews.was_audit`), pour la calibration de M9.
8. **Un clip déjà gardé le reste** pendant sa réparation, et si la nouvelle version est refusée.
9. **Une durée différente ne se répare pas** : le montage la coupe.

## Conséquences

- Migration `0013_repairs` : deux colonnes sur `takes`, des index. L’IR ne change pas.
- Seuils, poids et questions sont dans `config/qc.yaml` ; ils seront calibrés avec les décisions des
  personnes (M9-05).
- La synchronisation des lèvres n’est pas mesurée : `LIPSYNC_OFFSET` existe pour une personne qui le
  signale.
