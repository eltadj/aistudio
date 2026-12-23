# 0015 — Montage, sous-titres et publication d’un épisode

- Statut : accepté
- Date : 2026-12-23
- Tickets : M8-01 à M8-06

## Contexte

Le plan (section 18) décrit la post-production : une timeline OTIO, un assemblage FFmpeg, des
sous-titres tirés du script, une mise à l’échelle, trois ouvertures, puis la publication qui fusionne la
branche de l’épisode et enrichit la bibliothèque. Il suppose un GPU (Modal) et `pyloudnorm`. Le studio en
ligne n’a que Claude, fal et un petit worker (un processeur partagé, 1 Go).

## Décision

1. **FFmpeg fait tout le montage, sur le worker.** Coupes, mixage, incrustation (libass, Inter Bold
   embarquée), 720 → 1080 par un filtre de Lanczos, niveau sonore mesuré puis corrigé par `loudnorm` en
   deux passes. Aucun service payant, aucune dépendance de calcul : une version légère à revoir et les
   fichiers finaux sortent du même code (`post/render.py`). Un agrandissement par un modèle reste
   possible plus tard : ce serait un autre nœud du graphe de fabrication.
2. **Le montage est une fonction pure** (`post/timeline.py`) des plans, des prises gardées et de ce qu’on
   y entend. Il s’écrit en OpenTimelineIO (`timeline.otio`, relisible dans un logiciel de montage).
3. **Le texte d’un sous-titre est toujours celui du script** ; seul son moment vient du son. Quand un clip
   parle, il est transcrit une fois (`perception/speech.py`, ElevenLabs Scribe v2 sur fal, 0,008 $ la
   minute, compris dans le prix du lancement des clips). Sans service ou en cas d’échec, les silences du
   son placent les répliques ; à défaut, la durée du plan. Rien de tout cela n’arrête un épisode. M6
   relira la même transcription pour vérifier les répliques.
4. **Trois ouvertures d’un même film**, jamais une autre prise : « Ouverture directe », « Autre cadrage »
   (les deux premières secondes recadrées) et « Moment fort » (deux secondes d’un plan fort, puis le
   film). Le plan fort est le temps fort du script ; la personne peut en choisir un autre.
5. **Avant la porte finale, des versions légères ; après, les fichiers.** L’approbation lance l’export
   (trois films 1080 × 1920, un sans sous-titres, SRT, archive), puis la publication, puis les images
   proposées. Un échec ramène à la porte finale avec sa raison ; approuver recommence.
6. **Un épisode publié garde ses fichiers** (`episodes.build.release`) : rien de ce qui change ensuite
   (une prise, une voix, un réglage) ne les remplace.
7. **La publication fusionne d’abord, enrichit ensuite.** Les plus belles images des clips deviennent des
   références proposées (jamais approuvées) de qui elles montrent. Avec un embedder, une image trop loin
   des références officielles (garde de dérive) ou trop proche d’une autre est écartée ; sans embedder,
   aucun score n’est inventé et la personne juge à l’œil. Une référence garde d’où elle vient
   (`attrs.from_take` : épisode, plan, prise, instant). Un échec ici ne défait pas la publication.
8. **L’épisode doré** (`scripts/run_golden_episode.py`) joue tout le chemin par l’API, avec un vrai
   worker Temporal et les faux fournisseurs, réseau extérieur coupé. Il a sa propre étape de CI et reste
   hors de `pytest -q` (marqueur `golden`).

## Conséquences

- Aucune migration, aucun modèle d’IR changé. Deux sortes d’artefacts en plus dans le graphe de
  fabrication : `transcript` et `montage`.
- Un export prend quelques minutes sur le petit worker : ses délais sont larges (`config/workflows.yaml`)
  et rien n’attend dans une transaction.
- `config/production.yaml` porte les réglages du montage (`post`) et de l’enrichissement (`enrich`),
  `config/qc.yaml` ceux de l’écoute.
