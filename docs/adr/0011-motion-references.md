# 0011 — Références de mouvement : un clip par case, et ce qu’un modèle en fait

- Statut : accepté
- Date : 2026-12-22
- Ticket : L2-08

## Contexte

Le plan demande de courtes vidéos d’un personnage qui marche ou se retourne, gardées comme
références (rôle `motion`). Deux choses manquaient au contrat :

- une planche ne savait faire que des images ;
- `max_ref_videos` disait combien de vidéos un modèle accepte, sans dire quand. Chez Meta, une vidéo
  nouvelle peut partir d’une vidéo de référence ; la route équivalente de fal
  (`reference-to-video`) ne prend que des images et des sons, et n’accepte une vidéo que pour la modifier
  (`video-to-video`).

## Décision

1. Un ensemble de planche dit ce qu’il fabrique : `media: image | video`, `duration_s` et
   `references` (combien d’images du personnage partent avec chaque case : le concept, puis ses vues
   validées, de la plus proche de la face à la plus éloignée). « Mouvements » est un ensemble comme les
   autres : une génération par case (ADR 0008), le même workflow, la même validation. Un ensemble de
   clips a toujours le rôle `motion`.
2. Une vidéo ne devient `motion` que si un modèle de vidéo peut la reprendre : 4 à 30 s, 24 images par
   seconde, un des formats de sortie (`motion` dans `config/lab_presets.yaml`, `lab/motion.py`). Le
   contrôle se fait à la promotion, avec la raison en clair.
3. `supports.reference_videos` : une vidéo **nouvelle** accepte une vidéo de référence. Sans lui, le
   planificateur bloque la vidéo de référence avant le devis et dit quoi faire ; `max_ref_videos` garde
   son sens pour une modification.
4. Rejouer un mouvement avec fal, c’est modifier le clip entier (« Modifier la vidéo » dans la
   visionneuse, sans dessiner de zone).

## Conséquences

- Aucune migration : le rôle `motion` existait dans le schéma.
- Un mouvement ne part jamais de lui-même avec une mention : la personne (plus tard le compilateur,
  M4) le choisit.
- Un studio sans modèle de vidéo ne voit pas l’ensemble « Mouvements ».
