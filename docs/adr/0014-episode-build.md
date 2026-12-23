# 0014 — Fabriquer un épisode : prises, lancements et reprise depuis la base

- Statut : accepté
- Date : 2026-12-23
- Tickets : M5-01 à M5-08

## Contexte

Le plan (sections 12 et 13) donne le squelette de deux workflows : un par clip, un par épisode, ce
dernier attendant les portes (script, animatique, montage) au moyen de signaux. Deux choses ont changé
depuis : une prise est la vue de production d’une génération (révision 2), et l’expérience du Lab a
montré qu’un workflow qui dort des jours casse à chaque déploiement qui change son code.

## Décision

1. **La base dit où on en est, le workflow fait avancer.** `GenerateUnitWorkflow` et
   `EpisodeBuildWorkflow` ne gardent que ce qui est en cours. À chaque tour, une activité lit la base et
   répond ce qu’il y a à faire (`unit_next`, `episode_next`). Quand il n’y a plus rien à faire sans une
   personne (une porte, un lancement, une prise à revoir), le workflow se termine. Une décision s’écrit
   dans la base, puis réveille le workflow (`signal_with_start`, même identifiant) : un déploiement ou
   un redémarrage du worker ne perd rien et n’interrompt aucune attente.
2. **Une prise suit sa génération.** Le job du fournisseur reste conduit par `LabGenerationWorkflow`,
   sans copie de son code. `follow_job` traduit son état dans `takes.status`, dans la même transaction.
   Une panne passagère redemande la même génération (`attempts + 1`) ; un refus définitif abandonne la
   prise.
3. **Le budget est celui de l’épisode.** Une génération qui porte `episode_id` se réserve et se règle avec
   `scope = 'episode'`, liée à sa prise.
4. **Rien ne se repaie sans un lancement.** `generation_units.launched_key` garde la clé du clip au moment
   où une personne a vu son prix et l’a lancé. Le clip change (une réplique, une référence) : sa clé
   n’est plus celle-là, et il attend un nouveau lancement. Une prise abandonnée efface la marque. Un clip
   qui continue le précédent attend que celui-ci soit approuvé ; sa clé change alors (la dernière image
   s’ajoute à ses références) et la marque suit.
5. **`takes.cache_key`** dit de quelle version du clip vient une prise. Une personne peut garder une
   version antérieure : elle devient le fichier du clip d’aujourd’hui dans le graphe de build.
6. **`generations.shot_id`** relie une image clé ou une voix provisoire à son plan.
7. **`episodes.build`** garde l’état de fabrication qui n’est pas le statut : en pause, notes des portes,
   dernier problème, consigne donnée en route.

## Conséquences

- Migration 0012. Aucun modèle d’IR ne change.
- La transition `accepted → rejected` et le retour d’une prise écartée (`superseded`, `rejected` →
  `accepted`) sont permis à une personne : on peut revenir sur un choix.
- Les signaux du plan (`pause`, `amend`, `replace_reference`, `regenerate`, `set_mode`) existent ; leur
  effet est dans la base, le signal dit seulement de la relire.
