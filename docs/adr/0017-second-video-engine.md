# 0017 — Un second moteur vidéo : Seedance 2.5 sur fal

- Statut : accepté
- Date : 2026-12-23
- Ticket : M6-08

## Contexte

Le plan (section 10) prévoit un second moteur vidéo, pour ne pas dépendre d’un seul modèle. Seedance 2.5
est proposé par fal : la clé du studio suffit. Deux choses ne rentraient pas dans le contrat :

- son prix : fal facture des tokens, et dès qu’une vidéo est envoyée, les secondes **reçues** comptent
  avec les secondes produites, à un autre tarif (0,283 $ au lieu de 0,473 $ en 720p) ;
- une seule route, `reference-to-video`, sert aux références, aux modifications et aux continuations.

## Décision

1. `config/pricing.yaml` accepte `with_video_usd` sur un tarif à la seconde ; le catalogue le reprend dans
   `cost_usd_per_s_with_video`. `billed_seconds` compte alors les secondes envoyées et produites, et le grand
   livre les note dans l’unité `video_seconds`, pour qu’une correction de tarif les recalcule comme il faut.
2. `ResolvedReference.duration_s` (facultatif) porte la longueur d’une vidéo ou d’un son de référence. Une
   vidéo de longueur inconnue n’a pas de prix : la demande est refusée avant l’envoi.
3. `providers/seedance.py` passe la même suite de contrat que les deux adaptateurs de Muse Video 2
   (`tests/unit/test_video_contract.py`). Il partage avec eux la file, la clé et les erreurs de fal.
4. Une ou deux images de rôle `keyframe`, et rien d’autre, sont la première et la dernière image du clip.
5. Son dialecte (`seedance.j2`) hérite de celui de Muse Video 2 et ne change que le titre des plans
   (`Shot 1:`), que ce modèle suit pour couper.

## Conséquences

- Muse Video 2 reste le premier modèle vidéo du catalogue, donc celui des épisodes : Seedance coûte six
  fois plus. On le choisit dans le sélecteur du Lab, où il accepte aussi une vidéo de référence pour une
  vidéo nouvelle (ce que `fal.muse-video-2` refuse, ADR 0011).
- Aucune migration : `cost_ledger.unit` est un texte libre.
- À vérifier au premier essai réel, faute d’appel payant ici : que `extension` rend la suite seule, sans
  le clip envoyé ; que les formats 4:3, 1:1 et 21:9 sortent aux tailles du studio (sinon une modification
  de ces clips est refusée avant l’envoi, avec sa raison).
