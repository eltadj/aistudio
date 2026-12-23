# État du déploiement réel

Mis à jour le 23 décembre 2026 (ChatGPT Image et choix du modèle, ST-34 à ST-36, en cours de mise en ligne). Ce document décrit ce qui tourne en ligne, ce qui a été vérifié et ce qui reste à tester. Les procédures sont dans [`deploy.md`](deploy.md).

Le dépôt est public. Ce document ne contient donc aucun secret, ni les identifiants internes des comptes (projets Google, Neon, Temporal, nom de l’application Fly). Le créateur les garde dans ses tableaux de bord et dans son fichier privé.

## En résumé

| | Version | État |
| --- | --- | --- |
| **En cours de mise en ligne** | `efaf0a5`, envoyée le 23 décembre 2026 | ChatGPT Image 2.6 et sa qualité au choix (ST-34) ; un seul choix du modèle d’image, modifiable à tout moment depuis chaque écran (ST-35) ; l’écran suit l’Autopilot jusqu’à son arrêt (ST-36). Elle attend une CI verte ; aucune migration |
| **En ligne** (console et API) | `e2b29e7`, 23 décembre 2026, 17 h 28 UTC | Toute la feuille de route, de L2 à M9, et la correction du premier essai réel d’un script : l’API de Claude refusait le schéma de la réponse, trop grand à compiler (ST-32) ; la vérification du canon ne peut plus faire perdre un script payé (ST-33) |
| Version précédente | `168264b` (ST-30, 23 décembre) | Pour un retour arrière, voir [`deploy.md`](deploy.md), « Mettre à jour » ; aucune migration entre les deux |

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
| Fournisseurs | Claude (Anthropic) ; fal : Nano Banana 3 (images, par défaut), Muse Image 2, Muse Video 2 (vidéo, par défaut), Seedance 2.5 (vidéo, au choix dans le Lab), voix ElevenLabs v3 et Qwen 3, transcription Scribe v2 | Même clé fal qu’aujourd’hui. Pas de clé Meta directe, ni d’ElevenLabs en direct (inutile), ni de Modal (mesure d’identité) |

## Vérifié avant la mise en ligne

- CI verte : 1 181 tests du serveur et des workflows, les tests de la console, 130 parcours dans un navigateur, les captures de tous les composants et l’épisode de référence (d’une idée à ses fichiers, sans réseau).
- La répétition en conditions de production (ST-05) part d’un studio vide et finit par trois vidéos téléchargées : un univers, un personnage et un lieu au canon, un script, un storyboard, des clips avec leurs voix, le contrôle qualité, les décisions d’une personne, le montage, la publication, puis les comptes au centime. Console compilée, `STUDIO_ENV=prod`, vrais adaptateurs, réponses de Claude et de fal enregistrées.
- Aucun appel payant n’a été fait : la qualité des images et des vidéos d’un épisode reste à juger par le créateur.

## Vérifié en ligne

- `e2b29e7` : l’API annonce ce commit, la console de production est au même. L’écriture d’un script avec la vraie API n’a pas été essayée par nous (appel payant) : le prochain essai du créateur est le premier.
- Les migrations `0009` à `0017` sont passées par la commande de release. Elles ajoutent des tables et des colonnes et élargissent des contraintes ; aucune donnée n’est supprimée.
- L’API annonce ce commit et la console de production est au même. La page de connexion s’affiche (« Continuer avec Google ») et un visiteur non connecté est refusé.
- Une seule erreur côté console sur les 24 heures précédentes, avec les versions d’avant : le flux des mises à jour en direct coupé sept fois du côté de l’API, la dernière fois hors de toute mise en ligne. La cause n’est pas connue ; le navigateur rouvre le flux seul et relit l’état.

## À valider par le créateur, avec les vraies API

La session et son budget sont décrits dans [`deploy.md`](deploy.md), section 7 : une première soirée (T0 et T1, environ 2 $), puis un épisode complet (T2, environ 4 $ pour 45 secondes). Ce que la répétition ne prouve pas :

- la qualité des images et des vidéos, et la ressemblance du personnage d’un plan à l’autre ;
- la justesse du contrôle qualité sur de vrais clips : Claude les regarde, et l’avis du créateur reste le dernier ;
- les délais réels de fal et de Claude, et la concordance de la facture ;
- le temps d’export sur la petite machine du worker (1 Go, processeur partagé) : les quatre films d’un épisode de 45 secondes demandent 7 à 13 minutes de processeur, donc une dizaine de minutes en temps normal et une à trois heures si la machine a déjà beaucoup travaillé ; chaque fichier paraît dès qu’il est prêt ;
- Seedance 2.5, dont les réponses enregistrées suivent la documentation de fal, sans essai réel (ADR 0017) ;
- la fenêtre de connexion de Google, jamais jouée par les tests.

## Limites connues

- Pas de service GPU (Modal) sur ce studio : la ressemblance n’a pas de score, Claude compare les images et le dit. Le reste de l’épisode ne l’attend pas.
- Les apprentissages (« Qualité ») demandent des décisions avant de servir : 20 clips jugés pour les références, 30 pour la confiance. Avant cela, le studio suit ses règles.
- Les essais de modèles de vidéo sont payants : rien ne part la nuit tant qu’aucun montant n’est autorisé dans « Qualité ».
- Une seule image de style, la première, accompagne chaque nouvelle image et chaque clip ; les autres et le guide sont lus par Claude.

Les tickets sont suivis dans [`plan.md`](plan.md), section 20.
