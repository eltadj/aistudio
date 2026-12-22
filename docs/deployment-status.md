# État du déploiement réel

Mis à jour le 22 décembre 2026 (ST-90). Ce document décrit ce qui tourne en ligne, ce qui a été vérifié et ce qui reste à tester. Les procédures sont dans [`deploy.md`](deploy.md).

Le dépôt est public. Ce document ne contient donc aucun secret, ni les identifiants internes des comptes (projets Google, Neon, Temporal, nom de l’application Fly). Le créateur les garde dans ses tableaux de bord et dans son fichier privé.

## En résumé

| | Version | État |
| --- | --- | --- |
| **En ligne** (console et API) | `b383122` (M8-07a, 21 décembre) | L’ancienne version : aucune correction du jalon ST n’y est |
| **Prête dans le dépôt** | tête de la branche de production, ST-01 à ST-24 | Vérifiée (voir plus bas), **pas encore en ligne** |

**Ce qui bloque la mise en ligne** : le workflow *Deploy* tourne après chaque CI verte mais ne déploie rien, car cinq réglages manquent dans GitHub (*Settings → Secrets and variables → Actions*) : les secrets `FLY_API_TOKEN` et `VERCEL_TOKEN`, les variables `FLY_APP`, `VERCEL_ORG_ID` et `VERCEL_PROJECT_ID`. Seul le créateur peut les ajouter ([`deploy.md`](deploy.md), « Mettre à jour »). Ensuite, *Actions → Deploy → Run workflow* met l’API puis la console en ligne au même commit.

La console n’est pas déployée seule en attendant : elle demanderait à l’ancienne API des routes qui n’existent pas.

## Architecture en service

| Rôle | Service | Remarque |
| --- | --- | --- |
| Console (Next.js, `apps/web`) | Vercel, projet `aistudio`, région `fra1` | Déployée par le workflow GitHub *Deploy* après l’API (ST-04) ; les déploiements Git automatiques de la branche de production sont coupés |
| API et worker (une image, deux groupes de processus) | Fly.io, région `fra`, une machine `api` et une machine `worker` (shared-cpu-1x, 1 Go) | Déployés par le même workflow ; dès la prochaine version, `GET /api/v1/version` donne le commit en service |
| Base de données | Neon, Postgres 16 avec pgvector, connexion directe | Nécessaire pour `LISTEN/NOTIFY` (temps réel) |
| Médias | Cloudflare R2, bucket privé, URL présignées, règle CORS limitée au domaine de la console | |
| Orchestration | Temporal Cloud, file `studio` | |
| Connexion | Google OAuth (Auth.js), liste blanche `ALLOWED_EMAILS` des deux côtés | |
| Fournisseurs | Claude (Anthropic) ; fal : Nano Banana 3 (images, par défaut), Muse Image 2, Muse Video 2 | Même clé fal qu’aujourd’hui. Pas de clé Meta directe, ni d’ElevenLabs (voix), ni de Modal (mesure d’identité) |

Aucun nouveau réglage n’est requis sur Vercel ni sur Fly pour la nouvelle version.

## Vérifié sur la version prête

- CI verte, dont la répétition en conditions de production (ST-05) : la première soirée du créateur (T0 et T1) sur la console compilée, l’API et le worker en `STUDIO_ENV=prod`, avec les vrais adaptateurs et des réponses enregistrées.
- Mise à jour de la base depuis la version en ligne (migrations `0007` et `0008`), rejouée sur une copie locale remplie par les tests (28 tables, 1 232 lignes) : aucune ligne perdue ni modifiée, moins d’une seconde. Elles ajoutent une table et des colonnes (avec valeur par défaut) et élargissent des contraintes ; rien n’est supprimé.
- L’image de déploiement construite à ce commit : migration, API et worker démarrés, `/api/v1/version` donne le bon commit, la santé est bonne, le pré-vol n’a d’échec que sur la règle CORS du stockage local (elle existe sur R2). Base Ubuntu 24.04 locale et non celle de Docker Hub (limite de téléchargement atteinte) ; Fly construit l’image du dépôt.

## Vérifié en ligne sur `b383122` (21 décembre)

- Console en production et page de connexion Google affichée ; santé publique de l’API en HTTP 200 ; les deux machines Fly démarrées.
- Migrations appliquées par la commande de release ; pgvector présent.
- Accès à R2 (aller-retour d’un objet, URL présignée, CORS) et à Temporal (un worker écoute la file).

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
