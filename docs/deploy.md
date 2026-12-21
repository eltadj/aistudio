# Déployer le studio (M8-07a)

Premier déploiement, pour un premier test réel de bout en bout depuis l’interface web. Cible
du plan (section 4) : la console sur **Vercel**, l’API et le worker sur **Fly.io** (une seule
image, deux processus), **Neon** pour PostgreSQL + pgvector, **Cloudflare R2** pour le
stockage, **Temporal Cloud** pour les workflows, **Modal** pour les embeddings (facultatif).
Tout est réglé par variables d’environnement : aucun secret dans le dépôt, ni dans `fly.toml`.

```
navigateur ──► Vercel (apps/web, Auth.js Google) ──/api/v1/* + jeton court──► Fly.io « api »
     │                                                                            │
     └──── PUT/GET présignés ────► Cloudflare R2 ◄──── copie des sorties ──── Fly.io « worker »
                                                       Neon (Postgres) ◄── api + worker
                                                       Temporal Cloud  ◄── api démarre, worker exécute
```

Le navigateur n’appelle jamais l’API directement : la route `/api/v1/[...path]` de la console
vérifie la session Google et la liste blanche, puis signe un jeton de 5 minutes avec
`API_JWT_SECRET`. Seuls les fichiers passent directement entre le navigateur et R2 (URL
présignées), d’où la règle CORS du bucket.

## 1. Les clés, en un tableau

Générez d’abord deux secrets aléatoires, une fois :

```bash
openssl rand -base64 48   # API_JWT_SECRET (Vercel et Fly, la même valeur)
```

```bash
openssl rand -base64 32   # AUTH_SECRET (Vercel seulement)
```

| Variable | Où | Requise | Valeur |
|---|---|---|---|
| `STUDIO_ENV` | Vercel, Fly | oui | `prod` (déjà dans `fly.toml`) : cache les fakes, les routes `/dev` et la connexion sans mot de passe |
| `ALLOWED_EMAILS` | Vercel, Fly | oui | votre adresse Google, la même des deux côtés |
| `API_JWT_SECRET` | Vercel, Fly | oui | le secret généré ci-dessus (au moins 32 caractères) |
| `API_URL` | Vercel | oui | `https://<app-fly>.fly.dev` |
| `AUTH_SECRET` | Vercel | oui | le second secret généré |
| `AUTH_GOOGLE_ID`, `AUTH_GOOGLE_SECRET` | Vercel | oui | client OAuth Google (section 6) |
| `DATABASE_URL` | Fly | oui | Neon, connexion **directe** (section 2) |
| `S3_ENDPOINT_URL`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`, `S3_BUCKET` | Fly | oui | R2 (section 3) ; `S3_REGION=auto` par défaut |
| `TEMPORAL_ADDRESS`, `TEMPORAL_NAMESPACE`, `TEMPORAL_API_KEY` | Fly | oui | Temporal Cloud (section 4) |
| `CORS_ORIGINS` | Fly | oui | `https://<votre-console>.vercel.app` (lu aussi par le pré-vol pour vérifier R2) |
| `ANTHROPIC_API_KEY` | Fly | oui | Claude : profil du personnage, panneau Claude, juge |
| `META_MODEL_API_KEY` **ou** `FAL_KEY` | Fly | oui (l’une des deux) | `FAL_KEY` : Nano Banana 3 (modèle d’image par défaut), Muse Image 2 et Muse Video 2 ; `META_MODEL_API_KEY` : Muse Image 2 et Muse Video 2 par l’API de Meta, qui passe avant fal pour la vidéo quand les deux clés sont là |
| (portée de `FAL_KEY`) | fal | non | Pour « Rapprocher avec la facturation » sur la page Coûts, la clé doit pouvoir lire la facturation (`billing:usage:read`, préréglage BILLING ou FULL dans le tableau de bord fal). Sans cette portée, les générations marchent et la page l’explique |
| `ELEVENLABS_API_KEY` | Fly | non | étape 11 (voix) ; sans elle, l’étape est indisponible |
| `MODAL_TOKEN_ID`, `MODAL_TOKEN_SECRET` | Fly | non | cohérence d’identité des capsules (DINOv2) ; sans eux, la capsule montre la couverture mais pas l’identité |
| `AGENT_MODELS` | Fly | non | JSON pour changer les modèles Claude par agent ; défauts dans `studio_core/settings.py` |
| `SENTRY_DSN`, `LANGFUSE_*` | Fly | non | observabilité |

L’API **et** le worker lisent les mêmes secrets Fly (une application, deux groupes de
processus) : l’API en a besoin pour lister les modèles et chiffrer, le worker pour générer.

## 2. Base de données : Neon

1. Créez un projet Neon (PostgreSQL 16, région **AWS Europe Central 1 / Francfort**, à côté
   de Fly `fra` et Vercel `fra1`).
2. Dans *Connection details*, décochez **Connection pooling** : il faut l’hôte **direct**
   (sans `-pooler`). Les mises à jour en direct (`LISTEN/NOTIFY`) et les requêtes préparées
   ne passent pas par un pooler en mode transaction.
3. Remplacez le schéma par celui de SQLAlchemy + psycopg :
   `DATABASE_URL=postgresql+psycopg://USER:PASSWORD@ep-xxx.eu-central-1.aws.neon.tech/neondb?sslmode=require`

Pas besoin de créer `pgvector` à la main : la première migration l’installe (Neon le permet).
Supabase convient aussi (connexion directe ou *session pooler*, jamais le *transaction pooler*).

## 3. Stockage : Cloudflare R2

1. R2 → *Create bucket* : `studio` (emplacement Europe).
2. R2 → *Manage API tokens* → *Create API token* : permission **Object Read & Write**,
   limitée au bucket `studio`. Notez l’*Access Key ID* et le *Secret Access Key*.
3. Variables : `S3_ENDPOINT_URL=https://<ACCOUNT_ID>.r2.cloudflarestorage.com`,
   `S3_BUCKET=studio`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY` (`S3_REGION=auto` par défaut).
4. Bucket → *Settings* → *CORS policy* : collez `infra/deploy/r2-cors.json` en remplaçant
   l’origine par l’URL exacte de la console Vercel (ajoutez-en une par domaine). Sans cette
   règle, les imports d’images depuis le navigateur sont refusés.

Le bucket reste privé : tout passe par des URL présignées. Le studio copie chaque sortie des
fournisseurs dans R2 dès réception (règle 6).

## 4. Workflows : Temporal Cloud

1. Créez un namespace (région AWS `eu-central-1`), authentification **API key**.
2. Créez une clé d’API (*Settings → API Keys*, ou une clé de service account limitée au
   namespace).
3. Variables : `TEMPORAL_NAMESPACE=<namespace>.<compte>` (tel qu’affiché),
   `TEMPORAL_ADDRESS` = le *gRPC endpoint* indiqué pour l’authentification par clé d’API
   (de la forme `<région>.<cloud>.api.temporal.io:7233`), `TEMPORAL_API_KEY=<clé>`.
   Avec une clé, la connexion passe en TLS d’elle-même (`connect_temporal`).
4. `TEMPORAL_TASK_QUEUE=studio` est déjà dans `fly.toml` (l’API démarre, le worker écoute).

## 5. API et worker : Fly.io

Depuis la racine du dépôt, avec `flyctl` connecté :

```bash
fly launch --no-deploy --copy-config --name <app-fly>
```

```bash
fly secrets set ALLOWED_EMAILS="vous@gmail.com" API_JWT_SECRET="…" CORS_ORIGINS="https://<console>.vercel.app" DATABASE_URL="postgresql+psycopg://…" S3_ENDPOINT_URL="https://<ACCOUNT_ID>.r2.cloudflarestorage.com" S3_BUCKET="studio" S3_ACCESS_KEY_ID="…" S3_SECRET_ACCESS_KEY="…" TEMPORAL_ADDRESS="…:7233" TEMPORAL_NAMESPACE="…" TEMPORAL_API_KEY="…" ANTHROPIC_API_KEY="…" META_MODEL_API_KEY="…"
```

Facultatif, la voix et l’identité :

```bash
fly secrets set ELEVENLABS_API_KEY="…" MODAL_TOKEN_ID="…" MODAL_TOKEN_SECRET="…"
```

```bash
fly deploy
```

`fly deploy` construit `infra/deploy/Dockerfile` (Ubuntu 24.04, Python 3.12, FFmpeg, uv),
lance `alembic upgrade head` (commande de release) puis démarre une machine `api` (port 8000,
contrôle `GET /api/v1/health`) et une machine `worker`. Vérifiez ensuite, sans aucun appel
payant :

```bash
fly ssh console --process-group api -C "python scripts/preflight.py"
```

Le pré-vol contrôle pgvector, les migrations, `LISTEN/NOTIFY` (connexion directe), l’écriture
et la lecture présignée dans R2 et sa règle CORS pour `CORS_ORIGINS`, Temporal et la présence
d’un worker sur la file, FFmpeg, puis les modèles réels que le Lab proposera avec les clés
présentes. Une ligne `FAIL` bloque le test ; un `WARN` le limite (voix, identité).

Pour FFmpeg, le pré-vol fait tourner la vraie chaîne une fois : un clip H.264/AAC d’une
seconde, sa sonde, une normalisation et une vignette, avec les binaires et les délais de
`config/assets.yaml`. La ligne donne le temps de chaque étape. Elle échoue sur une vraie
erreur (l’étape et le message de FFmpeg) ou après `media.selfcheck_timeout_s` (60 s), et
avertit au-delà de `media.selfcheck_slow_s` (15 s) : au premier lancement sur une petite
machine, le chargement des bibliothèques de FFmpeg peut prendre plusieurs secondes.

Modal (facultatif, une fois, depuis votre machine) :

```bash
modal token new
```

```bash
modal deploy infra/modal/embed.py
```

Puis reportez `MODAL_TOKEN_ID` et `MODAL_TOKEN_SECRET` (dans `~/.modal.toml`) sur Fly.

## 6. Console : Vercel

1. Google Cloud Console → *APIs & Services → Credentials* → *Create OAuth client ID* (type
   *Web application*). *Authorized redirect URI* :
   `https://<console>.vercel.app/api/auth/callback/google`. Notez l’ID et le secret. Écran de
   consentement en mode *Testing*, avec votre adresse dans les *test users*.
2. Vercel → *Add New Project* → importez le dépôt GitHub. **Root Directory : `apps/web`**
   (Vercel reconnaît Next.js et l’espace de travail pnpm ; `apps/web/vercel.json` fixe la
   région `fra1`).
3. *Environment Variables* (Production) : `STUDIO_ENV=prod`, `API_URL`, `API_JWT_SECRET`,
   `ALLOWED_EMAILS`, `AUTH_SECRET`, `AUTH_GOOGLE_ID`, `AUTH_GOOGLE_SECRET`. Ne mettez
   **pas** `AUTH_DEV_LOGIN`.
4. *Deploy*. Si le domaine final diffère de celui prévu, mettez à jour l’URI de redirection
   Google, la règle CORS de R2 et `CORS_ORIGINS` sur Fly.

### Mettre à jour (après le premier déploiement)

Les versions suivantes partent d’un seul endroit, le workflow GitHub **Deploy**
(`.github/workflows/deploy.yml`) : quand la CI est verte sur la branche de production, il
déploie l’API et le worker sur Fly.io (`fly deploy`, migrations comprises), attend que
`GET /api/v1/version` donne le nouveau commit, puis seulement déploie la console sur Vercel au
même commit. Les déploiements Git automatiques de Vercel sont coupés pour cette branche
(`apps/web/vercel.json`, `git.deploymentEnabled`) : la console ne peut plus partir en avance
sur l’API. Si les deux versions diffèrent malgré tout, la console affiche un bandeau « Mise à
jour en cours » et propose de recharger.

À configurer une fois dans GitHub → *Settings → Secrets and variables → Actions* (jamais dans
une conversation ni dans le dépôt) :

| Type | Nom | Valeur |
|---|---|---|
| Secret | `FLY_API_TOKEN` | `fly tokens create deploy -a <app-fly>` |
| Secret | `VERCEL_TOKEN` | Vercel → *Account Settings → Tokens* |
| Variable | `FLY_APP` | le nom de l’application Fly |
| Variable | `VERCEL_ORG_ID` | l’ID de l’équipe Vercel (*Team Settings → General*) |
| Variable | `VERCEL_PROJECT_ID` | l’ID du projet (*Project Settings → General*) |

Sans eux, le workflow ne déploie rien et le dit (avertissement dans l’onglet *Actions*).

**Retour arrière** : *Actions → Deploy → Run workflow*, avec le commit à remettre en ligne
dans `ref`. Les migrations ne sont pas annulées : ne revenez pas avant un commit qui a ajouté
une migration sans vérifier qu’elle est compatible avec l’ancien code. Dépannage rapide de la
seule console : Vercel → *Deployments* → déploiement précédent → *Promote*, en sachant que le
bandeau signalera l’écart avec l’API.

La route proxy déclare `maxDuration = 300` : le flux des mises à jour en direct (SSE) est
coupé toutes les 5 minutes au plus et l’`EventSource` se reconnecte seul (l’état du flux,
dans le tiroir des tâches, passe brièvement à « Connexion… »).

## 7. Premier test depuis l’interface

Budget : le Lab est plafonné à 30 $ par jour (`config/budgets.yaml`) et toute action au-dessus
de 1 $ demande une confirmation ; chaque action payante affiche son estimation avant
« Lancer ». Tarifs de `config/capabilities.yaml` : image 0,04 $, vidéo 0,16 $/s, voix
0,30 $ / 1 000 caractères, plus quelques centimes de Claude par action.

1. Ouvrez la console, « Continuer avec Google » avec l’adresse de `ALLOWED_EMAILS`.
2. Le studio est vide : vous arrivez sur **Nouvel univers**. Créez-en un (nom, logline,
   format 16:9, durée, direction artistique, une image de style), ou **Importer la démo**
   (Moon Laundromat).
3. Accueil → **Nouveau personnage** : décrivez-le (étape 2, *Décrire*), « Structurer avec
   Claude » propose le profil (étape 3, estimation affichée d’abord), puis lancez les
   **concepts** (étape 4, 4 images ≈ 0,16 $) et comparez-en trois (étapes 5-6).
4. Choisissez un concept, lancez la **planche** (étape 7, vues et expressions ≈ 0,40 $ pour
   10 images), vérifiez les tags (8-9), approuvez des vues et marquez une **ancre**
   (étape 10) ; la capsule (étape 12) passe au vert quand la liste de contrôle est complète
   (avec Modal, la jauge d’identité s’affiche).
5. Étape 11 (si ElevenLabs) : trois voix proposées, écoutez-les, choisissez-en une.
6. Étapes 13-14 : **Proposer au canon**, puis approuvez l’entrée : le personnage reçoit son
   sceau (capsule v1).
7. Lab → nouvelle exploration → média **Vidéo**, mentionnez le personnage avec `@`, 6 s
   16:9 (≈ 0,96 $), « Lancer » : la vidéo arrive dans le tiroir des tâches puis dans la galerie.
8. *Coûts* (rail) : le détail du jour doit correspondre à la somme des estimations réglées.

Compter environ 2 à 3 $ pour ce parcours complet.

Avant l’interface, ou pour isoler un problème de fournisseur, le smoke de la tranche verticale
chiffre puis rejoue tout le parcours (concepts, feuille, identité, juge Claude, vidéo de 6 s)
à partir d’une machine qui a les mêmes variables :

```bash
uv run python scripts/smoke_vertical_slice.py --dry-run
```

```bash
uv run python scripts/smoke_vertical_slice.py
```

La seconde commande demande une confirmation (≈ 1,55 $) et écrit
`docs/smoke/<date>-vertical-slice.html`.

## 8. En cas de problème

| Symptôme | Cause probable |
|---|---|
| « Accès refusé » à la connexion | adresse absente de `ALLOWED_EMAILS` côté Vercel |
| 401 sur toutes les requêtes | `API_JWT_SECRET` différent entre Vercel et Fly, ou adresse absente de `ALLOWED_EMAILS` côté Fly |
| 502 « API unreachable » | `API_URL` faux, ou machine `api` arrêtée (`fly status`) |
| Import d’image refusé (CORS) | règle CORS R2 absente ou origine différente de l’URL de la console |
| Générations « en attente » sans fin | pas de worker (`fly status`, `fly logs --process-group worker`), ou `TEMPORAL_*` faux |
| Aucun modèle dans le sélecteur | ni `META_MODEL_API_KEY` ni `FAL_KEY` sur Fly |
| Actions Claude en 503 | `ANTHROPIC_API_KEY` absent |
| Mises à jour en direct figées | `DATABASE_URL` passe par un pooler en mode transaction |

Journaux : `fly logs` (JSON, secrets masqués). Santé : `https://<app-fly>.fly.dev/api/v1/health`.
