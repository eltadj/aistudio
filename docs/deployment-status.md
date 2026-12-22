# État du déploiement réel

Mis à jour le 22 décembre 2026 (ST-26). Ce document décrit ce qui tourne en ligne, ce qui a été vérifié et ce qui reste à tester. Les procédures sont dans [`deploy.md`](deploy.md).

Le dépôt est public. Ce document ne contient donc aucun secret, ni les identifiants internes des comptes (projets Google, Neon, Temporal, nom de l’application Fly). Le créateur les garde dans ses tableaux de bord et dans son fichier privé.

## En résumé

| | Version | État |
| --- | --- | --- |
| **En ligne** (console et API) | `45eccfa`, 22 décembre 2026, 18 h 12 UTC | La version stabilisée (ST-01 à ST-24) et les corrections du test réel du créateur : ST-25, [valider et refaire une image de planche](audit/2026-12-22-test-reel-planches.md) ; ST-26, un ancien échec daté et expliqué dans « Activité » |
| Version précédente | `02db4b1` (ST-25, 22 décembre) | Pour un retour arrière, voir [`deploy.md`](deploy.md), « Mettre à jour » |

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
| Fournisseurs | Claude (Anthropic) ; fal : Nano Banana 3 (images, par défaut), Muse Image 2, Muse Video 2, voix ElevenLabs v3 et Qwen 3 | Même clé fal qu’aujourd’hui. Pas de clé Meta directe, ni d’ElevenLabs en direct (inutile), ni de Modal (mesure d’identité) |

## Vérifié avant la mise en ligne

- CI verte, dont la répétition en conditions de production (ST-05) : la première soirée du créateur (T0 et T1) sur la console compilée, l’API et le worker en `STUDIO_ENV=prod`, avec les vrais adaptateurs et des réponses enregistrées.
- Mise à jour de la base depuis la version en ligne (migrations `0007` et `0008`), rejouée sur une copie locale remplie par les tests (28 tables, 1 232 lignes) : aucune ligne perdue ni modifiée, moins d’une seconde. Elles ajoutent une table et des colonnes (avec valeur par défaut) et élargissent des contraintes ; rien n’est supprimé.
- L’image de déploiement, construite au commit `1fdeb47` (même code que la version en ligne) : migration, API et worker démarrés, `/api/v1/version` donne le bon commit, la santé est bonne, le pré-vol n’a d’échec que sur la règle CORS du stockage local (elle existe sur R2). Base Ubuntu 24.04 locale et non celle de Docker Hub (limite de téléchargement atteinte) ; Fly construit l’image du dépôt.

## Vérifié en ligne sur `b6cf989`

- Migrations terminées sans erreur par la commande de release, puis les deux machines Fly remplacées et déclarées en bon état (le contrôle de l’API interroge `/api/v1/health`).
- L’API annonce le commit `b6cf989` ; la console de production est au même commit.
- La page de connexion s’affiche (« Continuer avec Google ») et l’API refuse un visiteur non connecté.
- Pré-vol (`scripts/preflight.py`) lancé sur Fly par le créateur : aucun échec. Il contrôle en plus le worker à l’écoute, la règle CORS de R2, FFmpeg et les modèles disponibles.

## Vérifié en ligne sur `45eccfa`

- Aucune migration : la base n’est pas modifiée. L’API annonce ce commit et la console de production est au même.
- La suite complète (serveur, navigateur, répétition de production, captures) est verte en CI sur ce commit. Le parcours des planches et la vidéo d’un personnage du canon n’ont pas été rejoués en ligne : ils demandent la session du créateur, et la vidéo est payante.

## À valider par le créateur, avec les vraies API

La session et son budget sont décrits dans [`deploy.md`](deploy.md), section 7. Ce que la répétition ne prouve pas :

- la qualité des images et des vidéos, et la ressemblance du personnage d’une scène à l’autre ;
- les délais réels de fal et de Claude, et la concordance de la facture ;
- la reprise d’une génération après une coupure et la tenue du temps réel sur une longue soirée, sur Vercel et Fly ;
- la fenêtre de connexion de Google, jamais jouée par les tests.

## Limites connues

- Pas de service de voix ni de mesure d’identité sur ce studio : l’étape Voix le dit et mène à la suite, la carte d’identité n’affiche pas de score.
- Les images de style sont gardées et affichées, mais pas envoyées aux modèles : c’est le texte de la direction artistique qui guide Claude.
- Une notification peut couvrir quelques secondes le bouton « Envoyer » du panneau Claude.

Les tickets sont suivis dans [`plan.md`](plan.md), section 20 (jalon ST).
