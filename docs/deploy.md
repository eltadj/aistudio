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
| `ELEVENLABS_API_KEY` | Fly | non | voix d’ElevenLabs en direct ; sans elle, les voix passent par `FAL_KEY` (ADR 0010) |
| `MODAL_TOKEN_ID`, `MODAL_TOKEN_SECRET` | Fly | non | cohérence d’identité des capsules (DINOv2) ; sans eux, la capsule montre la couverture mais pas l’identité |
| `BUFFER_API_KEY` | Fly | non | diffusion sur TikTok, Instagram et X (section 8) ; sans elle, la page « Comptes de diffusion » dit quoi faire et rien ne part |
| `ZERNIO_API_KEY` | Fly | non | diffusion sur YouTube et Facebook (section 8) |
| `ZERNIO_WEBHOOK_SECRET` | Fly | non | la signature des messages de Zernio ; sans lui, le studio demande lui-même où en est chaque envoi, un peu plus tard |
| `AGENT_MODELS` | Fly | non | JSON pour changer les modèles Claude par agent ; défauts dans `studio_core/settings.py` |
| `SENTRY_DSN` | Fly | non | les erreurs imprévues de l’API et du worker, envoyées à Sentry : le type, le message et l’endroit du code, sans requête, ni adresse, ni prompt |
| `LANGFUSE_HOST`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | Fly | non | le détail des appels à Claude, pour relire ce qui a été demandé et répondu |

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
fly secrets set ALLOWED_EMAILS="vous@gmail.com" API_JWT_SECRET="…" CORS_ORIGINS="https://<console>.vercel.app" DATABASE_URL="postgresql+psycopg://…" S3_ENDPOINT_URL="https://<ACCOUNT_ID>.r2.cloudflarestorage.com" S3_BUCKET="studio" S3_ACCESS_KEY_ID="…" S3_SECRET_ACCESS_KEY="…" TEMPORAL_ADDRESS="…:7233" TEMPORAL_NAMESPACE="…" TEMPORAL_API_KEY="…" ANTHROPIC_API_KEY="…" FAL_KEY="…"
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

```bash
modal deploy infra/modal/track.py
```

Le second suit les personnages d’un clip pour mesurer qui est qui ; sans lui, c’est Claude qui compare
les images du clip aux références officielles.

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
même commit. Les déploiements Git automatiques de Vercel sont coupés pour toutes les branches
(`apps/web/vercel.json`, `git.deploymentEnabled: false`) : la console ne peut plus partir en
avance sur l’API, et une branche de travail (`claude/…`) passe par la CI sans rien mettre en
ligne, ni version, ni aperçu. Si les deux versions diffèrent malgré tout, la console affiche un bandeau « Mise à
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

Les deux secrets vont dans *Repository secrets* (ou dans l’environnement GitHub `production`,
que le workflow lit aussi). Un jeton n’est jamais une variable : une variable se lit en clair.

Sans eux, le workflow ne déploie rien et le dit (avertissement dans l’onglet *Actions*).

Une fois les cinq réglages en place : *Actions → Deploy → Run workflow* (laissez `ref` vide)
met en ligne la dernière version de la branche, sans attendre un nouveau push.

**Retour arrière** : *Actions → Deploy → Run workflow*, avec le commit à remettre en ligne
dans `ref`. Les migrations ne sont pas annulées : ne revenez pas avant un commit qui a ajouté
une migration sans vérifier qu’elle est compatible avec l’ancien code. Dépannage rapide de la
seule console : Vercel → *Deployments* → déploiement précédent → *Promote*, en sachant que le
bandeau signalera l’écart avec l’API.

La route proxy déclare `maxDuration = 300` : le flux des mises à jour en direct (SSE) est
coupé toutes les 5 minutes au plus et l’`EventSource` se reconnecte seul (l’état du flux,
dans le tiroir des tâches, passe brièvement à « Connexion… »).

## 7. Session de test avec les vraies API

Le même parcours est rejoué à chaque version sur des réponses enregistrées
([`audit/2026-12-22-revue-production.md`](audit/2026-12-22-revue-production.md)). La session
réelle sert à juger ce que des enregistrements ne montrent pas : la qualité des images et des
vidéos, la ressemblance d’une scène à l’autre, les délais, la facture.

**Budget.** Fixez un crédit de **5 $** sur fal pour la session : le parcours ci-dessous coûte
environ 2 $ de fal aux tarifs de `config/pricing.yaml` (environ 0,06 $ par image Nano
Banana 3, 0,08 $ par seconde de vidéo), plus quelques dizaines de centimes de Claude. Le
studio s’arrête de lui-même à 30 $ par jour pour le Lab (`config/budgets.yaml`), affiche
l’estimation de chaque action payante avant de la lancer, et demande une confirmation
au-dessus de 1 $.

**Avant de commencer** : le pré-vol sans `FAIL` (section 5), et, dans la console, aucun
bandeau « Mise à jour en cours » (console et API au même commit).

| # | Geste | Ce qu’il faut voir | Coût estimé |
|---|---|---|---|
| T0.1 | Ouvrir la console, « Continuer avec Google » | L’accueil, ou **Nouvel univers** si le studio est vide ; vos univers et vos essais précédents sont toujours là | gratuit |
| T0.2 | Créer un univers avec une image de style | L’image, après rechargement, dans *World Engine → Direction artistique* | gratuit |
| T0.3 | *Coûts* → « Corriger l’historique » | Si vos premiers essais ont été comptés trop cher (0,04 $ l’image, 0,16 $ la seconde), « Écrire les corrections » les remet au bon tarif sans effacer de ligne | gratuit |
| T1.1 | Accueil → **Nouveau personnage**, une phrase de description, puis la fiche par Claude | Une fiche à relire, « Appliquer la fiche » | quelques centimes |
| T1.2 | Phase *Concepts* : 2 images, en choisir une (« Choisir ce concept ») | Deux propositions différentes, en grand d’un clic | 0,12 $ |
| T1.3 | Phase *Planche* : « Lancer les images » (12 vues et expressions), valider les bonnes, refaire une ratée | Une image par case, jamais une grille ; le même personnage partout | 0,72 $ |
| T1.4 | Phases *Voix* et *Canon* : « Oui, c’est lui », « Vérifier », « Faire entrer au canon », « Proposer au canon », puis approuver | L’étape Voix mène à la suite ; aucun score d’identité inventé ; le personnage est au canon | gratuit |
| T1.5 | « Préparer une vidéo test », 6 s | La vidéo se lit, avec le même personnage | 0,48 $ |
| T1.6 | Nouvelle exploration, `@` et son nom, une autre scène (2 images) | Le même visage et les mêmes vêtements dans un autre lieu | 0,12 $ |
| T1.7 | Sur l’une de ces images : « Animer », 6 s | La vidéo part de cette image exacte | 0,48 $ |
| T1.8 | *Coûts* → « Vérifier auprès de fal », puis « Rapprocher » | Le total du studio et celui de fal concordent | gratuit |

**Un épisode complet**, dans le même univers. Ajoutez **8 $** de crédit fal : un premier épisode de
45 secondes coûte environ 4 $ (dont 3,60 $ de vidéo), plus les plans à refaire. Il lui faut au moins un
personnage et un lieu au canon.

| # | Geste | Ce qu’il faut voir | Coût estimé |
|---|---|---|---|
| T2.1 | Accueil → **Nouveau lieu**, une phrase, puis *Directions* (4 images), *Perspectives*, *Canon* | Le même lieu sous plusieurs angles | 0,70 $ |
| T2.2 | *Production* : une idée d’épisode, « Créer l’épisode », puis « Écrire le script » | Un script à votre goût ; chaque réplique et chaque scène se corrigent à la main ou avec Claude, à droite | 0,30 $ au plus |
| T2.3 | « Approuver le script », puis « Dessiner le storyboard » | Une image par plan, vos personnages et votre lieu ; l’animatique avec des voix provisoires | 0,40 $ |
| T2.4 | Refaire une image de plan, retoucher sa description, puis « Approuver l’animatique » | Seul ce plan change | 0,06 $ par image |
| T2.5 | « Générer les clips » (le studio redemande au-dessus de 1 $) | Les clips avec les voix ; pour chacun, ce que le contrôle a vu | 3,60 $ pour 45 s |
| T2.6 | *À valider* : garder, refuser, noter ou réparer chaque prise | Une réparation laisse l’ancienne prise intacte | selon la réparation, prix affiché |
| T2.7 | « Approuver et publier », puis télécharger les fichiers | Quatre vidéos verticales 1080 × 1920 (trois ouvertures, une sans sous-titres), le son au même niveau, les sous-titres calés ; elles paraissent une à une, en une dizaine de minutes, ou plus longtemps si la petite machine du worker a déjà beaucoup travaillé | gratuit |

Facultatif : *Qualité* → « Lancer les essais » compare les modèles de vidéo sur six plans de 4 secondes,
environ 2 $ par modèle au tarif de Muse Video 2.

Pour chaque écart, notez l’étape (T1.3…), ce que vous attendiez et ce que vous avez vu ; une
capture suffit. Chaque écart devient un ticket ST.

Pour isoler un problème de fournisseur sans l’interface, le smoke de la tranche verticale
chiffre puis rejoue le parcours depuis une machine qui a les mêmes variables. La première
commande n’envoie rien ; la seconde est payante, demande une confirmation et écrit
`docs/smoke/<date>-vertical-slice.html` :

```bash
uv run python scripts/smoke_vertical_slice.py --dry-run
```

```bash
uv run python scripts/smoke_vertical_slice.py
```

## 8. Diffuser sur les réseaux

Le studio envoie un épisode publié par deux services gratuits (ADR 0025) : Buffer pour TikTok, Instagram et X,
Zernio pour YouTube et Facebook. Vous connectez vos comptes chez eux, avec votre propre session : le studio ne voit
ni mot de passe, ni jeton de réseau. Il lui faut une clé par service.

1. **Vos comptes.** Instagram en compte professionnel « créateur » ; Facebook avec une Page, un profil ne suffit
   pas ; TikTok reste un compte personnel, ne le convertissez pas.
2. **Buffer** (offre gratuite, trois comptes) : connectez-y TikTok, Instagram et X. Puis
   *Settings → API* (`https://publish.buffer.com/settings/api`) : une clé avec les droits `account:read`,
   `posts:read`, `posts:write`, `assets:read` et `assets:write`, rien de plus.
3. **Zernio** (offre gratuite, deux comptes, sans carte) : connectez-y votre chaîne YouTube et votre Page
   Facebook, puis créez une clé d’accès.
4. **Les clés sur Fly.io**, comme les autres, jamais dans une conversation ni dans le dépôt :

```bash
fly secrets set BUFFER_API_KEY="…" ZERNIO_API_KEY="…"
```

5. **Vérifiez** dans le studio : menu du compte, « Comptes de diffusion », « Vérifier les comptes ». Les cinq comptes
   apparaissent avec leur nom exact. Lire les comptes ne publie rien.

Facultatif, pour apprendre plus vite ce que devient un envoi : dans Zernio, *Webhooks*
(`https://zernio.com/dashboard/webhooks`), un webhook v2 vers
`https://<app-fly>.fly.dev/api/v1/distribution/webhooks/zernio`, abonné aux événements des publications
(`post.…`) et des comptes (`account.…`). Reportez le secret qu’il affiche (`whsec_…`) :

```bash
fly secrets set ZERNIO_WEBHOOK_SECRET="whsec_…"
```

**Déconnecter.** Chez Buffer ou Zernio, supprimez la clé ou le compte : au contrôle suivant, le studio le dit et
retient les envois de ce réseau ; les autres partent.

### Les premiers envois réels, un par un

Rien n’a encore été envoyé pour de vrai : la répétition (`pnpm --filter web e2e:prod`) joue les cinq réseaux sur des
réponses enregistrées. Chaque essai ci-dessous est gratuit et attend votre accord, un par un. Le studio n’envoie que
les fichiers d’un épisode publié : choisissez lequel avant chaque essai.

| Ordre | Essai | Visible par | Réussi si |
|---|---|---|---|
| 1 | YouTube, visibilité « Privée » | vous seul | le lien revient, la déclaration IA est posée |
| 2 | Facebook, visibilité « Brouillon » | vous seul | le brouillon est dans la Page, avec sa miniature |
| 3 | TikTok, compte passé en privé le temps de l’essai | vos abonnés | la vidéo part sans geste de votre part, la déclaration IA est visible |
| 4 | Instagram, Reel supprimé ensuite sur Instagram | tout le monde, quelques minutes | le lien revient, le cadrage est bon |
| 5 | X, message supprimé ensuite sur X | tout le monde, quelques minutes | la vidéo passe, avec sa déclaration IA |

L’essai 3 décide de la suite : si TikTok n’accepte pas l’envoi automatique de Buffer, le repli est Post for Me
(10 $ par mois), avec votre accord. Une publication en ligne ne se retire que depuis son réseau.

## 9. En cas de problème

| Symptôme | Cause probable |
|---|---|
| « Accès refusé » à la connexion | adresse absente de `ALLOWED_EMAILS` côté Vercel |
| 401 sur toutes les requêtes | `API_JWT_SECRET` différent entre Vercel et Fly, ou adresse absente de `ALLOWED_EMAILS` côté Fly |
| 502 « API unreachable » | `API_URL` faux, ou machine `api` arrêtée (`fly status`) |
| Import d’image refusé (CORS) | règle CORS R2 absente ou origine différente de l’URL de la console |
| Générations « en attente » sans fin | pas de worker (`fly status`, `fly logs --process-group worker`), ou `TEMPORAL_*` faux |
| Aucun modèle dans le sélecteur | ni `FAL_KEY` ni `META_MODEL_API_KEY` sur Fly |
| Actions Claude en 503 | `ANTHROPIC_API_KEY` absent |
| Mises à jour en direct figées | `DATABASE_URL` passe par un pooler en mode transaction |

Journaux : `fly logs` (JSON, secrets masqués). Santé : `https://<app-fly>.fly.dev/api/v1/health`.
