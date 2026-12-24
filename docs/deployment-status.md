# État du déploiement réel

Mis à jour le 24 décembre 2026 (un clip part de son image validée, ST-37 à ST-43). Ce document décrit ce qui tourne en ligne, ce qui a été vérifié et ce qui reste à tester. Les procédures sont dans [`deploy.md`](deploy.md).

Le dépôt est public. Ce document ne contient donc aucun secret, ni les identifiants internes des comptes (projets Google, Neon, Temporal, nom de l’application Fly). Le créateur les garde dans ses tableaux de bord et dans son fichier privé.

## En résumé

| | Version | État |
| --- | --- | --- |
| **En ligne** (console et API) | `475708a`, 24 décembre 2026, 23 h 28 UTC | Un clip part de son image validée, envoyée seule, avec un extrait de la voix de chacun (ST-37, ST-43) ; « Départ » ou « Inspiration » dit et modifiable (ST-38) ; même trait, même lumière et décor net demandés partout (ST-39) ; contrôle « Personnage collé sur le décor » (ST-40) ; planche « En situation » (ST-41) ; prix juste de « Modifier la vidéo » et de « Prolonger » (ST-42) |
| Version précédente | `efaf0a5` (ST-34 à ST-36, 23 décembre) | Pour un retour arrière, voir [`deploy.md`](deploy.md), « Mettre à jour » ; aucune migration entre les deux |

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
| Fournisseurs | Claude (Anthropic) ; fal : Nano Banana 3 (images, par défaut), ChatGPT Image 2.6 Flare et Sunburst, Muse Image 2 (images, au choix dans tout le studio), Muse Video 2 (vidéo, par défaut), Seedance 2.5 (vidéo, au choix dans le Lab), voix ElevenLabs v3 et Qwen 3, transcription Scribe v2 | Même clé fal qu’aujourd’hui. Pas de clé Meta directe, ni d’ElevenLabs en direct (inutile), ni de Modal (mesure d’identité) |

## Vérifié avant la mise en ligne

- CI verte : 1 293 tests du serveur et des workflows, 379 tests de la console, 133 parcours dans un navigateur, les captures de tous les composants et l’épisode de référence (d’une idée à ses fichiers, sans réseau).
- La répétition en conditions de production (ST-05) part d’un studio vide et finit par trois vidéos téléchargées : un univers, un personnage et un lieu au canon, un script, un storyboard, des clips avec leurs voix, le contrôle qualité, les décisions d’une personne, le montage, la publication, puis les comptes au centime. Console compilée, `STUDIO_ENV=prod`, vrais adaptateurs, réponses de Claude et de fal enregistrées.
- Trois essais réels de dialogue ont été faits avec l’accord du créateur (6,11 $) : ils ont fait choisir la méthode des clips (ADR 0022). Rien d’autre n’a été payé : la qualité d’un épisode entier reste à juger par le créateur.

## Vérifié en ligne

- `475708a` : l’API annonce ce commit, la console de production est au même, sa page de connexion répond, sans erreur enregistrée. Les consignes de lumière (ST-39), le contrôle « collé sur le décor » (ST-40) et la planche « En situation » (ST-41) n’ont tourné qu’avec des modèles simulés : le premier clip du créateur est leur premier essai réel.
- Aucune image n’a été faite par nous avec ChatGPT Image 2.6 (appel payant) : la première du créateur est le premier essai réel. Les prix des qualités basse et moyenne sont à confirmer par la facturation de fal (« Coûts », « Rapprocher »).
- L’écriture d’un script avec la vraie API n’a pas été essayée par nous (appel payant) : le prochain essai du créateur est le premier.
- Les migrations `0009` à `0017` sont passées par la commande de release. Elles ajoutent des tables et des colonnes et élargissent des contraintes ; aucune donnée n’est supprimée.
- La page de connexion s’affiche (« Continuer avec Google ») et un visiteur non connecté est refusé.
- Une seule erreur côté console sur les 24 heures précédentes, avec les versions d’avant : le flux des mises à jour en direct coupé sept fois du côté de l’API, la dernière fois hors de toute mise en ligne. La cause n’est pas connue ; le navigateur rouvre le flux seul et relit l’état.

## À valider par le créateur, avec les vraies API

La session et son budget sont décrits dans [`deploy.md`](deploy.md), section 7 : une première soirée (T0 et T1, environ 2 $), puis un épisode complet (T2, environ 4 $ pour 45 secondes). Ce que la répétition ne prouve pas :

- la qualité des images et des vidéos, et la ressemblance du personnage d’un plan à l’autre ;
- la justesse du contrôle qualité sur de vrais clips : Claude les regarde, et l’avis du créateur reste le dernier ;
- les délais réels de fal et de Claude, et la concordance de la facture ;
- le temps d’export sur la petite machine du worker (1 Go, processeur partagé) : les quatre films d’un épisode de 45 secondes demandent 7 à 13 minutes de processeur, donc une dizaine de minutes en temps normal et une à trois heures si la machine a déjà beaucoup travaillé ; chaque fichier paraît dès qu’il est prêt ;
- Seedance 2.5, dont les réponses enregistrées suivent la documentation de fal, sans essai réel (ADR 0017) ;
- la fenêtre de connexion de Google, jamais jouée par les tests ;
- l’image de fin d’un plan, facultative : pas encore construite, son essai comparatif (3,22 $) attend l’accord du créateur.

## Limites connues

- Pas de service GPU (Modal) sur ce studio : la ressemblance n’a pas de score, Claude compare les images et le dit. Le reste de l’épisode ne l’attend pas.
- Les apprentissages (« Qualité ») demandent des décisions avant de servir : 20 clips jugés pour les références, 30 pour la confiance. Avant cela, le studio suit ses règles.
- Les essais de modèles de vidéo sont payants : rien ne part la nuit tant qu’aucun montant n’est autorisé dans « Qualité ».
- Une seule image de style, la première, accompagne chaque nouvelle image et chaque clip ; les autres et le guide sont lus par Claude.

Les tickets sont suivis dans [`plan.md`](plan.md), section 20.
