# État du déploiement réel

Mis à jour le 29 décembre 2026 (table de montage, TM-01 à TM-07). Ce document décrit ce qui tourne en ligne, ce qui a été vérifié et ce qui reste à tester. Les procédures sont dans [`deploy.md`](deploy.md).

Le dépôt est public. Ce document ne contient donc aucun secret, ni les identifiants internes des comptes (projets Google, Neon, Temporal, nom de l’application Fly). Le créateur les garde dans ses tableaux de bord et dans son fichier privé.

## En résumé

| | Version | État |
| --- | --- | --- |
| **En ligne** (console et API) | `4e9c3bb`, 29 décembre 2026, 17 h 06 UTC | Table de montage (TM-01 à TM-07, ADR 0026) : couper, rallonger, déplacer, retirer, ajouter des vidéos, des images, des sons et des titres, accorder les couleurs ; coupe à la fin du geste pour les prochains clips ; une image tirée d’un clip n’écarte plus l’image officielle d’un personnage (ST-52) |
| Version précédente | `6432afa` (diffusion sur les réseaux, D-01 à D-08, 27 décembre) | Pour un retour arrière, voir [`deploy.md`](deploy.md), « Mettre à jour » ; la migration `0020` entre les deux ajoute ce que demande la table de montage, et ne supprime rien |

Le workflow GitHub *Deploy* est configuré : chaque push dont la CI est verte met l’API puis la console en ligne. Ne rien pousser pendant une session de test du créateur, sauf avec `[skip ci]` pour une simple mise à jour de document : une mise en ligne redémarre le worker.

## Architecture en service

| Rôle | Service | Remarque |
| --- | --- | --- |
| Console (Next.js, `apps/web`) | Vercel, projet `aistudio`, région `fra1` | Déployée par le workflow GitHub *Deploy* après l’API (ST-04) ; les déploiements Git automatiques de la branche de production sont coupés |
| API et worker (une image, deux groupes de processus) | Fly.io, région `fra`, une machine `api` et une machine `worker` (shared-cpu-1x, 1 Go) | Déployés par le même workflow ; `GET /api/v1/version` donne le commit en service |
| Base de données | Neon, Postgres 16 avec pgvector, connexion directe | Nécessaire pour `LISTEN/NOTIFY` (temps réel) |
| Médias | Cloudflare R2, bucket privé, URL présignées, règle CORS limitée au domaine de la console | |
| Orchestration | Temporal Cloud, file `studio` | |
| Connexion | Google OAuth (Auth.js), liste blanche `ALLOWED_EMAILS` des deux côtés | |
| Fournisseurs | Claude (Anthropic) ; fal : Nano Banana 3 (images, par défaut), ChatGPT Image 2.6 Flare et Sunburst, Muse Image 2 (images, au choix dans tout le studio), Muse Video 2 (vidéo, par défaut), Seedance 2.5 et HeyGen Video 1 (vidéo, au choix dans tout le studio), voix ElevenLabs v3 et Qwen 3, transcription Scribe v2 | Même clé fal qu’aujourd’hui. Pas de clé Meta directe, ni d’ElevenLabs en direct (inutile), ni de Modal (mesure d’identité) |
| Diffusion | Buffer (TikTok, Instagram, X) et Zernio (YouTube, Facebook) | Clés à poser par le créateur : [`deploy.md`](deploy.md), section 8 |

## Vérifié avant la mise en ligne

- CI verte : tests du serveur et des workflows (1 642), 490 tests de la console, 145 parcours dans un navigateur, les captures de tous les composants et l’épisode de référence (d’une idée à ses fichiers, sans réseau).
- La répétition en conditions de production (ST-05) part d’un studio vide et finit par trois vidéos téléchargées : un univers, un personnage et un lieu au canon, un script, un storyboard, des clips avec leurs voix, le contrôle qualité, les décisions d’une personne, un film repris à la main sur la table de montage, la publication, la diffusion sur cinq comptes (Facebook refuse une fois, puis est relancé seul), puis les comptes au centime. Console compilée, `STUDIO_ENV=prod`, vrais adaptateurs, réponses de Claude, de fal, de Buffer et de Zernio enregistrées.
- Trois essais réels de dialogue ont été faits avec l’accord du créateur (6,11 $) : ils ont fait choisir la méthode des clips (ADR 0022). Rien d’autre n’a été payé : la qualité d’un épisode entier reste à juger par le créateur.

## Vérifié en ligne

- `4e9c3bb` : l’API annonce ce commit, la console de production est au même et sa page de connexion répond, sans erreur enregistrée depuis la mise en ligne.
- La table de montage a été essayée en local avec les onze vrais plans du premier épisode, lus à la vitesse normale. En ligne, elle n’a pas été ouverte par nous (il faut la connexion du créateur).
- La fin des gestes n’a été lue que sur des réponses simulées, et aucun clip n’a encore été fait avec la consigne de durée : le prochain épisode du créateur est le premier essai réel.
- Rien n’a été envoyé à un vrai réseau, et aucun compte n’est connecté : les cinq premiers essais, un par un avec l’accord du créateur, sont dans [`deploy.md`](deploy.md), section 8.
- Aucune vidéo n’a été faite par nous avec HeyGen Video 1 (appel payant) : la première du créateur est le premier essai réel.
- Les contrôles de continuité n’ont tourné qu’avec des réponses simulées : « Vérifier le film » sur le premier épisode du créateur est leur premier essai réel.
- Prix annoncé d’un épisode de onze plans pour ces contrôles : 2,70 $ au plus (fiche 0,41, storyboard 0,37, clips 1,43, film 0,50). Le prix réel est à lire dans « Coûts » après un premier épisode.
- Aucune image n’a été faite par nous avec ChatGPT Image 2.6 (appel payant) : la première du créateur est le premier essai réel. Les prix des qualités basse et moyenne sont à confirmer par la facturation de fal (« Coûts », « Rapprocher »).
- L’écriture d’un script avec la vraie API n’a pas été essayée par nous (appel payant) : le prochain essai du créateur est le premier.
- Les migrations `0009` à `0020` sont passées par la commande de release. Elles ajoutent des tables et des colonnes et élargissent des contraintes ; aucune donnée n’est supprimée.
- La page de connexion s’affiche (« Continuer avec Google ») et un visiteur non connecté est refusé.
- Une seule erreur côté console sur les 24 heures précédentes, avec une version d’avant : le flux des mises à jour en direct coupé une fois du côté de l’API, à 0 h 12 UTC. La cause n’est pas connue ; le navigateur rouvre le flux seul et relit l’état.

## À valider par le créateur, avec les vraies API

La session et son budget sont décrits dans [`deploy.md`](deploy.md), section 7 : une première soirée (T0 et T1, environ 2 $), puis un épisode complet (T2, environ 4 $ pour 45 secondes). Ce que la répétition ne prouve pas :

- la qualité des images et des vidéos, et la ressemblance du personnage d’un plan à l’autre ;
- la justesse du contrôle qualité sur de vrais clips : Claude les regarde, et l’avis du créateur reste le dernier ;
- les délais réels de fal et de Claude, et la concordance de la facture ;
- le temps d’export sur la petite machine du worker (1 Go, processeur partagé) : les quatre films d’un épisode de 45 secondes demandent 7 à 13 minutes de processeur, donc une dizaine de minutes en temps normal et une à trois heures si la machine a déjà beaucoup travaillé ; chaque fichier paraît dès qu’il est prêt ;
- Seedance 2.5 et HeyGen Video 1, dont les réponses enregistrées suivent la documentation de fal, sans essai réel (ADR 0017 et 0024) ;
- la diffusion : Buffer et Zernio n’ont été joués que sur des réponses écrites d’après leur documentation (ADR 0025) ;
- la fenêtre de connexion de Google, jamais jouée par les tests ;
- l’image de fin d’un plan, facultative : pas encore construite, son essai comparatif (3,22 $) attend l’accord du créateur.

## Limites connues

- Pas de service GPU (Modal) sur ce studio : la ressemblance n’a pas de score, Claude compare les images et le dit. Le reste de l’épisode ne l’attend pas.
- Les apprentissages (« Qualité ») demandent des décisions avant de servir : 20 clips jugés pour les références, 30 pour la confiance. Avant cela, le studio suit ses règles.
- Les essais de modèles de vidéo sont payants : rien ne part la nuit tant qu’aucun montant n’est autorisé dans « Qualité ».
- Une seule image de style, la première, accompagne chaque nouvelle image et chaque clip ; les autres et le guide sont lus par Claude.

Les tickets sont suivis dans [`plan.md`](plan.md), section 20.
