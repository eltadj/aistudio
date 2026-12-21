# État du déploiement réel

Mis à jour le 21 décembre 2026 (ST-04). Ce document décrit ce qui tourne en ligne, ce qui a été vérifié et ce qui reste à tester. Les procédures sont dans [`deploy.md`](deploy.md).

Le dépôt est public. Ce document ne contient donc aucun secret, ni les identifiants internes des comptes (projets Google, Neon, Temporal, nom de l’application Fly). Le créateur les garde dans ses tableaux de bord et dans son fichier privé.

## Architecture en service

| Rôle | Service | Remarque |
| --- | --- | --- |
| Console (Next.js, `apps/web`) | Vercel, projet `aistudio`, région `fra1` | Déployée par le workflow GitHub *Deploy* après l’API (ST-04) ; les déploiements Git automatiques de la branche de production sont coupés |
| API et worker (une image, deux groupes de processus) | Fly.io, région `fra`, une machine `api` et une machine `worker` (shared-cpu-1x, 1 Go) | Déployés par le workflow GitHub *Deploy* après une CI verte, une fois ses secrets et variables configurés (ST-04) ; `GET /api/v1/version` donne le commit en service |
| Base de données | Neon, Postgres 16 avec pgvector, connexion directe | Nécessaire pour `LISTEN/NOTIFY` (temps réel) |
| Médias | Cloudflare R2, bucket privé, URL présignées, règle CORS limitée au domaine de la console | |
| Orchestration | Temporal Cloud, file `studio` | |
| Connexion | Google OAuth (Auth.js), liste blanche `ALLOWED_EMAILS` des deux côtés | |
| Fournisseurs | Claude (Anthropic) ; Muse Image 2 et Muse Video 2 via Fal | Pas de clé Meta directe, ni d’ElevenLabs (voix), ni de Modal (mesure d’identité) |

Version déployée : commit `b383122` (M8-07a), pour la console et pour l’API.

## Vérifié

- Console en production (`READY`) et page de connexion Google affichée.
- Santé publique de l’API (`/api/v1/health`) en HTTP 200 ; les deux machines Fly démarrées.
- Migrations appliquées par la commande de release ; pgvector présent.
- Accès à R2 (aller-retour d’un objet, URL présignée, CORS) et à Temporal (un worker écoute la file).
- Pré-vol dans les conteneurs : 12 OK, 2 avertissements (pas de voix, pas de Modal), 1 échec intermittent sur FFmpeg (ST-03).
- Journaux Vercel du 21 décembre : la console est utilisée et le flux temps réel est coupé toutes les 5 minutes par la limite des fonctions Vercel (ST-02).

## Pas encore validé

- Le parcours complet du créateur après connexion : création d’univers, import et affichage de références, génération réelle d’images et de vidéos, passage au canon, réutilisation des capsules d’une scène à l’autre.
- Les appels payants réels (Claude, Fal) depuis la console, et la cohérence des coûts estimés, réservés et facturés.
- La reprise d’un job après une coupure, l’annulation, la reconnexion du flux sur une longue durée.
- La cohérence d’identité mesurée : sans Modal, la capsule n’a pas de score d’identité ; la cohérence reste une validation visuelle du créateur.

## Problèmes connus

Ils sont suivis par le jalon ST de [`plan.md`](plan.md), section 20.

| Ticket | Problème |
| --- | --- |
| ST-02 | Flux temps réel coupé toutes les 5 minutes par Vercel ; le tiroir de jobs peut afficher un job terminé comme « en cours » |
| ST-03 | Contrôle FFmpeg du pré-vol qui dépasse parfois 5 s sur une petite machine |
| ST-04 | Console et API qui pouvaient se retrouver à des versions différentes après un push. Corrigé dans le dépôt (workflow *Deploy*, bandeau de version dans la console) ; actif dès que les secrets `FLY_API_TOKEN`, `VERCEL_TOKEN` et les variables `FLY_APP`, `VERCEL_ORG_ID`, `VERCEL_PROJECT_ID` sont ajoutés dans GitHub |
