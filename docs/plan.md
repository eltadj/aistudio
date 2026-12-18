# AI Animation Studio : plan d’exécution du développement

Dec 18, 2026 · @Hello

Ce document est la spécification d’implémentation du studio décrit dans « AI animation studio: system design ». Il est écrit pour qu’un agent de code (Claude Code ou équivalent) puisse construire le MVP ticket par ticket.

## 1. Mode d’emploi pour l’agent de code

Lis ce document dans l’ordre pour comprendre le produit, puis exécute les tickets de la section 20 dans l’ordre du graphe des jalons. Chaque ticket est petit, testable et indépendant du réseau payant.

1. **Lis les sections 2 et 3 avant d’écrire du code.** Elles fixent l’intention et le vocabulaire ; les noms de classes, tables et fonctions en découlent.
2. **Un ticket = une branche = une pull request.** Ne mélange pas deux tickets. Le message de commit commence par l’identifiant du ticket (`M3-04: ...`).
3. **Un ticket est terminé quand ses critères d’acceptation sont vérifiés par des tests qui passent en CI.** Pas de critère sans test, sauf ceux marqués « vérification manuelle ».
4. **Aucun appel payant dans les tests.** Utilise `FakeVideoBackend`, `FakeImageBackend`, `FakeLLM` et des réponses enregistrées (cassettes). Les appels réels ne passent que par `scripts/smoke_*.py`, lancés à la main.
5. **Les schémas IR (section 9), le DDL (section 7) et l’interface fournisseur (section 10) sont des contrats.** Pour les modifier, écris d’abord une ADR courte dans `docs/adr/NNNN-titre.md`, puis modifie code, migration et types générés dans la même PR.
6. **En cas d’ambiguïté,** choisis l’option la plus simple compatible avec les principes de la section 2, note-la en une ligne dans `docs/decisions.md`, et continue. Ne bloque pas.
7. **Les valeurs marquées « à calibrer »** (seuils, budgets, nombres de prises) sont des points de départ. Mets-les dans la configuration, jamais en dur.
8. **Identifiants en anglais, documentation en français ou en anglais.** Le code, les tables, les colonnes et les événements sont en anglais.
9. **Tiens `CLAUDE.md` à jour** (section 21) quand une convention change.

## 2. L’idée : ce que l’on construit et pourquoi

On construit un studio d’animation natif IA : une application unique où un créateur seul produit en continu des séries animées originales de 30 à 60 secondes pour TikTok, Instagram Reels et YouTube Shorts, avec des personnages, des lieux et une histoire qui restent cohérents sur des centaines d’épisodes.

### Le problème

Les générateurs vidéo actuels (Muse Video 2, Seedance 2.5, Veo…) produisent d’excellents clips isolés. Mais ils n’ont **aucune mémoire** : chaque appel repart de zéro, le visage d’un personnage dérive, une pièce se réorganise d’un plan à l’autre, un accessoire change de main. Produire une *série* exige de l’état (le canon), de la sélection (quelles références envoyer), de la vérification (le résultat est-il juste ?) et de la réparation. C’est ce que ce logiciel apporte.

### La solution en une phrase

**Une série est traitée comme du code** : le canon est une base de données versionnée, chaque épisode est une *compilation* de ce canon vers des requêtes de génération, les générateurs sont des back ends interchangeables, et la continuité est une suite de tests qui s’exécute sur chaque prise.

### Ce que vit l’utilisateur

1. Il écrit une intention en une phrase : « Épisode 14 : Gus retrouve la chaussette perdue de l’épisode 3, transformée en écharpe. »
2. L’agent showrunner (Claude Opus) interroge le canon, propose un script et signale les conflits avec le canon.
3. L’utilisateur approuve le script (porte 1), puis un animatique généré automatiquement (porte 2).
4. Le système compile, génère en parallèle, vérifie chaque prise, répare ce qui est faux.
5. L’utilisateur ne revoit que les exceptions (porte 3) ; le système assemble et exporte en 9:16.
6. À la publication, les faits de l’épisode entrent dans le canon et les verdicts de l’utilisateur entraînent le système.

### Principes non négociables

- **P1 — L’état appartient au studio.** Canon, assets, lignage et labels vivent dans Postgres et notre stockage objet. Meta ne conserve les vidéos générées que 30 jours : on copie chaque sortie immédiatement.
- **P2 — Les générateurs sont interchangeables.** Tout passe par une représentation intermédiaire (IR) et un adaptateur par fournisseur.
- **P3 — Rien ne modifie le canon sans change set validé.** Les attributs du noyau d’identité exigent une approbation humaine.
- **P4 — Tout artefact est adressé par son contenu (SHA-256) et traçable** jusqu’à la ligne de script et la décision qui l’ont produit.
- **P5 — Chaque appel payant passe par le `BudgetGuard`.** Un épisode a un budget plafond ; le dépasser arrête le workflow.
- **P6 — Révision par exception.** L’humain ne voit que ce qui est incertain, plus un échantillon d’audit.
- **P7 — Orchestration déterministe.** Le non-déterminisme (LLM, générateurs, réseau) est confiné aux activités Temporal.
- **P8 — Le développement ne coûte rien en génération.** Fakes et cassettes partout dans les tests.

### Périmètre du MVP

| Inclus (phases 0 à 3 de la feuille de route) | Exclu du MVP |
| --- | --- |
| Un univers, une série, un utilisateur | Multi-utilisateur, rôles, partage (phase 4) |
| World Ledger, change sets, lint du canon | Base de graphe dédiée |
| Capsules d’identité, embeddings, index vectoriel | Fine-tuning de modèles (LoRA) |
| Compilateur IR, regroupement en beats, planificateur de références à règles | Planificateur appris (phase 3, après 200 prises labellisées) |
| Adaptateurs Muse Video 2, Muse Image 2, Fake ; Seedance 2.5 en second | Contrôle profondeur et pose (Wan VACE, phase 4) |
| Workflows Temporal avec trois portes humaines | Publication automatique sur les plateformes |
| Perception : identité, contrats, dialogue ; réparation edit, continue, régénération | Détection fine d’artefacts de mouvement |
| Console : bande de plans, file de revue, inspecteur de canon, chat, carte de l’histoire | Éditeur de timeline complet, graphe de nœuds |
| Stage 3D simple et plaques de point de vue (phase 3) | Reconstruction 3D automatique des personnages |
| Export 9:16 avec sous-titres et trois variantes d’accroche | Télémétrie de rétention des plateformes |

### Mesures de succès

| Mesure | Cible MVP (à calibrer) |
| --- | --- |
| Minutes humaines par épisode de 45 s | Moins de 60, puis moins de 30 |
| Taux d’unités acceptées sans réparation | Plus de 50 % |
| Coût de génération par épisode | Plafond configurable, par défaut 50 $ |
| Erreurs de continuité trouvées après publication | Zéro bloquante |
| Épisodes par semaine, une série | 10 en fin de phase 3 |

## 3. Glossaire du domaine

Ces termes sont le vocabulaire du code : chaque ligne donne le nom à utiliser dans les classes, tables et événements.

| Terme | Nom dans le code | Définition |
| --- | --- | --- |
| Univers | `Universe` | Monde fictif complet : bible, règles, entités, canon. Peut porter plusieurs séries. |
| Série | `Series` | Suite d’épisodes dans un univers, avec un format (ratio, durée cible). |
| Épisode | `Episode` | Unité publiée (30–60 s). Se construit sur une branche du canon. |
| Scène, beat | `Scene`, `Beat` | Découpage narratif. Un beat est un moment dramatique de 5 à 15 s. |
| Plan | `Shot` | Unité de montage : un cadrage, une durée, un contenu. |
| Unité de génération | `GenerationUnit` | Groupe de plans consécutifs générés en un seul appel (10–30 s), même lieu et même distribution. |
| Prise | `Take` | Une tentative de génération (ou de réparation) d’une unité. Plusieurs prises par unité. |
| Canon | `canon` | Ensemble des faits vrais de l’univers, à un instant de l’histoire. |
| World Ledger | `ledger` | Journal append-only des événements du canon. Seule source de vérité. |
| Événement | `Event` | Fait atomique daté en temps d’histoire (`story_pos`) et en temps de décision (`decided_at`). |
| Projection | `Projection` | Vue calculée en rejouant les événements : état d’une entité, relations, connaissances. |
| Branche | `branch` | Version du canon. `main` est publiée ; chaque épisode travaille sur `ep-<n>`. |
| Change set | `ChangeSet` | Lot d’événements proposé contre une révision de base ; validé, approuvé, puis appliqué. |
| Golden record | `golden record` | Fiche de référence d’une entité, avec la provenance de chaque attribut. |
| Noyau d’identité / surface | `core` / `surface` | Attributs qui ne changent jamais sans approbation (visage, silhouette, palette) / attributs mobiles (tenue, blessure, humeur). |
| Capsule d’identité | `Capsule` | Ensemble des références d’une entité : vues, expressions, tenues, mouvements, voix, exemples négatifs. |
| Ancre | `anchor` | Image canonique approuvée d’une capsule ; jamais remplacée automatiquement. |
| Stage | `Stage` | Proxy 3D d’un lieu récurrent (glTF) avec échelle, lumières et marques. |
| Marque | `Mark` | Point nommé d’un stage (« comptoir », « sécheuse 3 »). |
| Plaque de point de vue | `ViewpointPlate` | Image rendue depuis la caméra exacte d’un plan sur le stage, utilisée comme référence. |
| Contrat de plan | `ShotContract` | Préconditions et postconditions sur l’état du monde, vérifiées après génération. |
| Package de références | `ReferencePackage` | Liste ordonnée des références envoyées dans une requête, avec leur rôle. |
| Back end / adaptateur | `VideoBackend`, `ImageBackend` | Traduit l’IR en requête d’un fournisseur et gère son cycle de job. |
| Registre de capacités | `CapabilityRegistry` | Fichier YAML des limites, coûts et scores de chaque modèle. |
| Défaut | `Defect` | Écart typé et horodaté entre l’IR attendue et la prise perçue. |
| Opérateur de réparation | `RepairOperator` | Action corrective : édition, continuation, re-doublage, régénération. |
| Clé de cache | `cache_key` | SHA-256 de toutes les entrées d’un artefact. |
| Context pack | `ContextPack` | Extrait de canon compilé pour une tâche d’agent (2 000 à 5 000 tokens). |
| Porte | `Gate` | Point d’approbation humaine : script, animatique, final. |
| Chips de raison | `reasons` | Raisons standard d’un rejet (« visage hors modèle », « mauvaise tenue »…). |

## 4. Stack technique complète

Python porte tout ce qui touche à l’IA, aux données et à l’orchestration ; TypeScript porte l’interface. Postgres est l’unique base de données. Utilise la dernière version stable de chaque outil et fige-la dans les lockfiles (`uv.lock`, `pnpm-lock.yaml`).

### Backend et données

| Besoin | Choix | Rôle dans le studio |
| --- | --- | --- |
| Langage | Python 3.12+ | API, workers, perception, agents |
| Paquets Python | uv (workspace) | Monorepo Python, lockfile unique |
| API HTTP | FastAPI + Uvicorn | REST et Server-Sent Events |
| Schémas | Pydantic v2 | IR, DTO d’API, validation des sorties LLM ; export JSON Schema |
| ORM et migrations | SQLAlchemy 2 (async) + Alembic, driver psycopg 3 | Accès base, migrations versionnées |
| Base de données | PostgreSQL 16+ avec pgvector | Ledger, production, lignage, embeddings |
| Hébergement base | Neon ou Supabase (pgvector disponible) ; Docker en local | Base managée |
| Stockage objet | S3 compatible : Cloudflare R2 en prod, MinIO en local ; client boto3 | Assets adressés par contenu, URLs présignées pour les fournisseurs |
| Orchestration | Temporal (SDK Python `temporalio`) ; `temporal server start-dev` en local, Temporal Cloud en prod | Workflows durables, reprises, signaux des portes humaines |
| Templates de prompts | Jinja2 | Dialectes des fournisseurs, prompts d’agents |
| HTTP sortant | httpx (async) + tenacity | Appels fournisseurs, retries |
| Logs | structlog (JSON) | Logs corrélés par `episode_id`, `take_id` |

### IA et génération

| Besoin | Choix | Détail |
| --- | --- | --- |
| Agent showrunner | Anthropic API, `claude-opus-5-5` | Planification, script, change sets ; tool use + validation Pydantic ; cache de prompt pour la bible |
| Agents spécialistes | `claude-sonnet-5-5` | Continuité, cinématographie, dialogues |
| Questions QC en volume | `claude-haiku-5-5` (vision) | Questions oui/non sur des images échantillonnées |
| Vidéo principale | Meta Model API, modèle `muse-video-2.0` | Base `https://api.meta.ai/v1`, `POST /v1/videos` en JSON, sondage du job, téléchargement MP4 |
| Vidéo, secours | fal : `meta/muse-video-2/reference-to-video`, `continue-video`, `video-to-video` | Même modèle via file d’attente fal |
| Vidéo, second back end | Seedance 2.5 (fal ou Together) | Jusqu’à 30 images, 10 vidéos, 10 audios ; première et dernière image |
| Images | Muse Image 2 (Meta Model API, endpoints compatibles OpenAI Images ; ou fal `meta/muse-image-2`, `meta/muse-image-2/edit`) | Turnarounds, keyframes, restylage des plaques |
| Voix temporaires et design de voix | ElevenLabs API | Animatique, références de voix, re-doublage |
| Contrôle structurel (phase 4) | Wan VACE (fal ou auto-hébergé) | Profondeur, pose, inpainting |

### Perception (GPU)

| Besoin | Choix | Détail |
| --- | --- | --- |
| Exécution GPU | Modal (fonctions serverless) | Aucune machine GPU à gérer ; appelé depuis les activités Temporal |
| Embeddings d’identité | DINOv2 ViT-L/14 (1 024 dimensions) via `transformers` ; tête apprise en PyTorch | Score de ressemblance par personnage |
| Détection | Grounding DINO (vocabulaire ouvert) | Trouver personnages et accessoires par description |
| Segmentation et suivi | SAM 2 | Masques et pistes par personnage dans un clip |
| Profondeur | Depth Anything V2 | Positions relatives approximatives |
| Parole | WhisperX (horodatage par mot) | Comparer les répliques au script |
| Locuteurs | pyannote.audio | Diarisation et empreinte de voix |
| Coupes | PySceneDetect | Découper une unité en plans |

### Média et post-production

| Besoin | Choix |
| --- | --- |
| Encodage, montage, normalisation | FFmpeg (appelé en sous-processus), PyAV pour lire les frames |
| Timeline d’échange | OpenTimelineIO |
| Loudness | pyloudnorm (mesure) + filtre FFmpeg `loudnorm` |
| Sous-titres | SRT et ASS générés depuis le script, incrustés par FFmpeg (libass) |
| Upscaling 720p vers 1080×1920 | Upscaler via fal (à choisir) ou Real-ESRGAN sur Modal |

### Frontend

| Besoin | Choix |
| --- | --- |
| Framework | Next.js (App Router) + React + TypeScript strict |
| Style et composants | Tailwind CSS + shadcn/ui |
| Données serveur | TanStack Query ; client généré par `openapi-typescript` |
| État local | Zustand |
| Formulaires | react-hook-form + zod |
| Stage 3D | three + @react-three/fiber + @react-three/drei ; modèles glTF |
| Audio | wavesurfer.js |
| Types IR partagés | JSON Schema exporté depuis Pydantic, converti par `json-schema-to-typescript` |
| Temps réel | EventSource (SSE) |
| Auth MVP | Auth.js, un seul utilisateur autorisé par e-mail |

### Qualité, tests, livraison

| Besoin | Choix |
| --- | --- |
| Lint et format | ruff, mypy (strict sur `packages/core`), ESLint, Prettier, pre-commit |
| Tests Python | pytest, pytest-asyncio, hypothesis, testcontainers (Postgres), vcrpy (cassettes), environnement de test Temporal |
| Tests web | Vitest, Playwright |
| CI | GitHub Actions |
| Déploiement | Vercel (web) ; Fly.io ou Render (API et workers, images Docker) ; Modal (GPU) |
| Observabilité | OpenTelemetry, Langfuse (traces LLM), Sentry (erreurs), Temporal UI |
| Optimisation (phase 3) | OR-Tools (contraintes), scikit-learn (calibration isotone) |

### Prix à surveiller

fal affiche Muse Video 2 à 0,08 $ par seconde et annonce en même temps une remise de lancement de 50 % jusqu’au 1er janvier. Le prix normal pourrait donc être le double : configure le budget avec 0,16 $/s tant que la grille officielle de Meta n’est pas confirmée.

## 5. Architecture des services

Trois services à déployer (console, API, worker), Temporal pour la durabilité, deux stockages qui portent tout l’état, un service GPU, et des fournisseurs loués appelés uniquement depuis le worker (et depuis l’API pour le chat).

*Diagram: Le worker fait le travail ; l’état reste dans Postgres et R2 (architecture des services · 3 services déployés, 3 stockages, 4 fournisseurs)*

Le worker lit et écrit Postgres et R2 et appelle Modal pour le GPU ; la console envoie et lit les fichiers directement sur R2 via des URLs présignées fournies par l’API.

| Service | Responsabilité | Ne fait jamais |
| --- | --- | --- |
| Console | Affichage, saisie, revue, Stage 3D, rendu des plaques | Appeler un fournisseur ou la base |
| API | Validation des entrées, lecture des projections, propositions de change sets, démarrage et signaux de workflows, chat | Longs traitements, génération |
| Worker | Toute exécution longue ou payante, en activités Temporal idempotentes | Logique dans le code de workflow (déterministe uniquement) |
| Modal | Inférence GPU sans état | Stocker quoi que ce soit |

**Idempotence des activités** : chaque activité qui écrit reçoit une clé (`take_id`, `cache_key`) et vérifie avant d’agir si le résultat existe déjà. Une activité relancée par Temporal ne doit jamais soumettre deux fois le même job payant : `submit` enregistre `provider_job_id` avant de rendre la main, et une relance reprend le sondage de ce job.

## 6. Structure du dépôt

Un seul dépôt, un workspace uv pour Python et un workspace pnpm pour le web. Toute la logique métier vit dans `packages/core` ; l’API et le worker ne sont que des adaptateurs fins autour de cette librairie.

```text
studio/
├── CLAUDE.md                     # conventions pour l'agent de code (section 21)
├── README.md
├── pyproject.toml                # workspace uv
├── pnpm-workspace.yaml
├── .env.example                  # toutes les variables, aucune valeur secrète
├── docs/
│   ├── adr/                      # décisions d'architecture numérotées
│   ├── decisions.md              # petites décisions prises pendant le code
│   └── plan.md                   # export de ce document
├── infra/
│   ├── docker-compose.yml        # postgres+pgvector, minio, temporal dev, langfuse
│   ├── Dockerfile.api
│   ├── Dockerfile.worker
│   └── modal/                    # apps Modal GPU (perception, upscale)
├── config/
│   ├── capabilities.yaml         # registre des modèles (section 10)
│   ├── qc_thresholds.yaml        # seuils de QC à calibrer
│   ├── budgets.yaml              # plafonds par épisode et par jour
│   └── reasons.yaml              # chips de raison de la revue
├── packages/
│   ├── core/                     # librairie Python « studio_core »
│   │   └── studio_core/
│   │       ├── ir/               # modèles Pydantic de l'IR (section 9)
│   │       ├── db/               # modèles SQLAlchemy, session, repositories
│   │       ├── ledger/           # events, store, projections, branches, changesets, lint
│   │       ├── assets/           # stockage adressé par contenu, capsules, embeddings
│   │       ├── stages/           # stages, marques, caméras, plaques
│   │       ├── compiler/         # lowering, passes, refplanner, dialects/
│   │       ├── providers/        # base.py, registry.py, budget.py, meta_muse_video.py,
│   │       │                     # meta_muse_image.py, fal_muse.py, seedance.py, fake.py
│   │       ├── agents/           # showrunner, specialists, tools, context_packs, prompts/
│   │       ├── perception/       # sampling, identity, vlm_checks, asr, speakers, defects
│   │       ├── repair/           # operators, planner
│   │       ├── post/             # otio, assemble, captions, loudness, presets
│   │       ├── production/       # épisodes, plans, unités, machine à états des prises
│   │       ├── buildgraph/       # cache keys, artifacts, invalidation
│   │       ├── learning/         # outcomes, calibration, reference policy (phase 3)
│   │       └── settings.py       # pydantic-settings, lit .env
│   └── ts-types/                 # types TypeScript générés (ne pas éditer)
├── services/
│   ├── api/                      # FastAPI : routers/, deps.py, sse.py, main.py
│   └── worker/                   # Temporal : workflows/, activities/, main.py
├── apps/
│   └── web/                      # Next.js
│       ├── app/                  # routes (section 17)
│       ├── components/           # shot-strip, review-queue, stage, chat, canon
│       └── lib/                  # client API généré, hooks, stores Zustand
├── migrations/                   # Alembic
├── tests/
│   ├── unit/
│   ├── integration/              # Postgres et MinIO via testcontainers
│   ├── workflows/                # environnement de test Temporal
│   ├── golden/                   # épisode doré de bout en bout avec fakes
│   ├── cassettes/                # réponses fournisseurs enregistrées
│   └── fixtures/media/           # petits MP4, PNG, WAV libres de droits
└── scripts/
    ├── export_schemas.py         # Pydantic -> JSON Schema -> TypeScript
    ├── seed_demo_universe.py     # univers « Moon Laundromat » de démonstration
    ├── run_golden_episode.py
    └── smoke_muse_video.py       # appel réel, lancé à la main uniquement
```

Règle de dépendance : `services/*` et `apps/web` dépendent de `packages/*`, jamais l’inverse. Dans `studio_core`, `ir` ne dépend de rien ; `providers` ne connaît pas `ledger` ; seuls `compiler` et `agents` lisent le ledger.

## 7. Modèle de données

Une seule base Postgres porte le canon, la production, le lignage et les embeddings. Le DDL ci-dessous est la première migration Alembic (ticket M0-04) ; les liens entre groupes passent par `assets` (capsules et prises), `branches` (épisodes) et `change_sets` (événements).

*Diagram: 23 tables en trois groupes : canon, production, stockage et lignage (modèle de données · 23 tables, clés étrangères indiquées dans chaque boîte)*

```sql
create extension if not exists vector;
create extension if not exists pgcrypto;

-- ===== Canon =====
create table universes (
  id uuid primary key default gen_random_uuid(),
  slug text unique not null,
  name text not null,
  bible_md text not null default '',
  style jsonb not null default '{}',
  config jsonb not null default '{}',          -- règles de lint (YAML parsé), seuils propres à l'univers
  created_at timestamptz not null default now()
);

create table entities (
  id uuid primary key default gen_random_uuid(),
  universe_id uuid not null references universes(id),
  kind text not null check (kind in ('character','location','prop','outfit','voice','creature','faction')),
  slug text not null,
  name text not null,
  description_short text not null default '',  -- utilisée par la détection (Grounding DINO)
  created_at timestamptz not null default now(),
  unique (universe_id, slug)
);

create table branches (
  universe_id uuid not null references universes(id),
  name text not null,                         -- 'main', 'ep-14'
  base_seq bigint not null default 0,
  status text not null default 'open' check (status in ('open','merged','abandoned')),
  created_at timestamptz not null default now(),
  primary key (universe_id, name)
);

create table change_sets (
  id uuid primary key default gen_random_uuid(),
  universe_id uuid not null references universes(id),
  branch text not null,
  base_seq bigint not null,
  author_kind text not null check (author_kind in ('agent','human','perception')),
  author text not null,
  summary text not null,
  ops jsonb not null,                          -- liste d'événements proposés
  status text not null check (status in ('proposed','invalid','awaiting_approval','approved','applied','rejected','conflicted')),
  validation jsonb not null default '{}',
  created_at timestamptz not null default now(),
  decided_at timestamptz,
  foreign key (universe_id, branch) references branches(universe_id, name)
);

create table events (
  id uuid primary key,                         -- UUIDv7
  seq bigint generated always as identity unique,
  universe_id uuid not null references universes(id),
  branch text not null,
  type text not null,
  subject_id uuid references entities(id),
  story_pos bigint not null,
  payload jsonb not null,
  source jsonb not null,                       -- {"kind":"script|human|agent|perception","ref":"..."}
  change_set_id uuid references change_sets(id),
  decided_at timestamptz not null default now(),
  superseded_by uuid references events(id),
  foreign key (universe_id, branch) references branches(universe_id, name)
);
create index events_subject_idx on events (universe_id, branch, subject_id, story_pos);
create index events_type_idx on events (universe_id, type);
create index events_payload_idx on events using gin (payload jsonb_path_ops);

create table entity_state_snapshots (
  universe_id uuid not null,
  branch text not null,
  entity_id uuid not null references entities(id),
  story_pos bigint not null,
  last_seq bigint not null,
  state jsonb not null,
  primary key (universe_id, branch, entity_id, story_pos)
);

-- ===== Stockage =====
create table assets (
  id uuid primary key default gen_random_uuid(),
  sha256 char(64) unique not null,
  kind text not null check (kind in ('image','video','audio','mesh','splat','text','json','timeline')),
  mime text not null,
  bytes bigint not null,
  width int, height int, duration_ms int, fps numeric(6,3),
  storage_key text not null,                   -- cas/sha256/ab/cd/<sha256>.<ext>
  meta jsonb not null default '{}',
  created_at timestamptz not null default now()
);

create table capsule_items (
  id uuid primary key default gen_random_uuid(),
  entity_id uuid not null references entities(id),
  asset_id uuid not null references assets(id),
  role text not null check (role in ('anchor','view','expression','outfit','detail','motion','voice','negative','style','plate')),
  tags text[] not null default '{}',
  view_yaw smallint, view_pitch smallint,      -- degrés, pour nearest_views
  outfit_slug text,
  is_anchor boolean not null default false,
  status text not null default 'candidate' check (status in ('candidate','approved','retired')),
  embedding vector(1024),
  embedding_model text,
  approved_at timestamptz,
  created_at timestamptz not null default now()
);
create index capsule_embedding_idx on capsule_items using hnsw (embedding vector_cosine_ops);

create table stages (
  id uuid primary key default gen_random_uuid(),
  location_entity_id uuid not null references entities(id),
  version int not null default 1,
  scene_asset_id uuid references assets(id),   -- glTF
  marks jsonb not null default '[]',           -- [{name, x, y, z}]
  cameras jsonb not null default '[]',         -- [{id, shot_id, position, target, lens_mm}]
  lights jsonb not null default '[]',
  meters_per_unit numeric not null default 1,
  unique (location_entity_id, version)
);

-- ===== Production =====
create table series (
  id uuid primary key default gen_random_uuid(),
  universe_id uuid not null references universes(id),
  slug text not null, name text not null,
  format jsonb not null default '{"aspect":"9:16","target_seconds":45}',
  unique (universe_id, slug)
);

create table episodes (
  id uuid primary key default gen_random_uuid(),
  series_id uuid not null references series(id),
  number int not null,
  title text not null default '',
  branch text not null,
  status text not null default 'draft' check (status in ('draft','planning','script_review','blocking','animatic_review','generating','paused_budget','final_review','publishing','published','abandoned')),
  intent text not null default '',
  story_ir jsonb,
  budget_usd numeric(10,2) not null default 50,
  spent_usd numeric(10,2) not null default 0,
  reserved_usd numeric(10,2) not null default 0,
  workflow_id text,
  created_at timestamptz not null default now(),
  published_at timestamptz,
  unique (series_id, number)
);

create table shots (
  id uuid primary key default gen_random_uuid(),
  episode_id uuid not null references episodes(id) on delete cascade,
  key text not null,                           -- 'ep14.sh04'
  ordinal int not null,
  ir_version int not null default 1,
  shot_ir jsonb not null,
  status text not null default 'planned' check (status in ('planned','blocked','animatic_ok','generating','candidate','needs_review','approved','rejected')),
  approved_take_id uuid,
  unique (episode_id, ordinal), unique (episode_id, key)
);

create table generation_units (
  id uuid primary key default gen_random_uuid(),
  episode_id uuid not null references episodes(id) on delete cascade,
  key text not null,                           -- 'ep14.uA'
  shot_ids uuid[] not null,
  backend_id text not null,
  unit_ir jsonb not null,
  reference_package jsonb not null,
  cache_key char(64) not null,
  status text not null default 'pending',
  unique (episode_id, key)
);

create table takes (
  id uuid primary key default gen_random_uuid(),
  unit_id uuid not null references generation_units(id) on delete cascade,
  parent_take_id uuid references takes(id),
  operator text not null default 'generate' check (operator in ('generate','edit','trim_continue','redub','regenerate_shot','regenerate_unit')),
  repair_depth int not null default 0,
  backend_id text not null,
  model text not null,
  provider_job_id text,
  request jsonb not null,
  request_hash char(64) not null,
  status text not null default 'queued',      -- voir section 13
  attempts int not null default 0,
  cost_usd numeric(10,4) not null default 0,
  output_asset_id uuid references assets(id),
  take_confidence real,
  error jsonb,
  created_at timestamptz not null default now(),
  submitted_at timestamptz, finished_at timestamptz
);
create index takes_status_idx on takes (status);
alter table shots add foreign key (approved_take_id) references takes(id);

create table qc_checks (
  id uuid primary key default gen_random_uuid(),
  take_id uuid not null references takes(id) on delete cascade,
  shot_id uuid references shots(id),
  check_type text not null,                    -- identity, predicate, dialogue, speaker, intent, duration
  entity_id uuid references entities(id),
  predicate_id text,
  score real, passed boolean,
  t_start_ms int, t_end_ms int,
  details jsonb not null default '{}',
  created_at timestamptz not null default now()
);

create table defects (
  id uuid primary key default gen_random_uuid(),
  take_id uuid not null references takes(id) on delete cascade,
  shot_id uuid references shots(id),
  code text not null,
  severity text not null check (severity in ('low','medium','high','blocker')),
  confidence real not null,
  t_start_ms int not null, t_end_ms int not null,
  description text not null,
  evidence jsonb not null default '{}',
  origin text not null default 'perception' check (origin in ('perception','human')),
  status text not null default 'open' check (status in ('open','repairing','fixed','accepted','wontfix'))
);

create table repairs (
  id uuid primary key default gen_random_uuid(),
  defect_ids uuid[] not null,
  operator text not null,
  instruction text not null default '',
  input_take_id uuid not null references takes(id),
  output_take_id uuid references takes(id),
  predicted_success real,
  succeeded boolean,
  cost_usd numeric(10,4) not null default 0,
  created_at timestamptz not null default now()
);

create table reviews (
  id uuid primary key default gen_random_uuid(),
  item_type text not null check (item_type in ('take','shot','change_set','capsule_item','episode')),
  item_id uuid not null,
  verdict text not null check (verdict in ('accept','reject','fix')),
  reasons text[] not null default '{}',
  note text,
  note_anchor jsonb,                           -- {t_ms, x, y}
  was_audit boolean not null default false,
  reviewer text not null,
  created_at timestamptz not null default now()
);

-- ===== Lignage, coûts, évaluations =====
create table artifacts (
  cache_key char(64) primary key,
  kind text not null,
  inputs jsonb not null,
  asset_id uuid references assets(id),
  created_at timestamptz not null default now()
);
create table artifact_edges (
  parent_key char(64) not null references artifacts(cache_key),
  child_key char(64) not null references artifacts(cache_key),
  primary key (parent_key, child_key)
);

create table cost_ledger (
  id uuid primary key default gen_random_uuid(),
  episode_id uuid references episodes(id),
  take_id uuid references takes(id),
  provider text not null,
  kind text not null check (kind in ('reservation','settlement','release')),
  units numeric not null, unit text not null,  -- secondes, images, tokens
  usd numeric(10,4) not null,
  created_at timestamptz not null default now()
);

create table model_evals (
  backend_id text not null,
  shot_class text not null,                    -- 'cu_single', 'ms_two_chars', 'ws_location'
  metric text not null,                        -- 'first_pass_accept', 'identity_mean'
  value real not null, n int not null,
  updated_at timestamptz not null default now(),
  primary key (backend_id, shot_class, metric)
);

create table chat_messages (
  id uuid primary key default gen_random_uuid(),
  universe_id uuid not null references universes(id),
  episode_id uuid references episodes(id),
  role text not null check (role in ('user','assistant','tool')),
  content jsonb not null,
  selection jsonb,
  created_at timestamptz not null default now()
);
```

## 8. World Ledger : événements, projections, branches, change sets

Le canon est un journal d’événements append-only dans la table `events`. Tout le reste (état d’une entité, relations, connaissances, emplacement des accessoires) est une projection recalculée à partir de ce journal.

### Temps de l’histoire

Chaque événement porte `story_pos`, un entier `bigint` triable :

```python
def story_pos(episode: int, scene: int = 0, beat: int = 0, shot: int = 0) -> int:
    # 16 bits par niveau ; episode jusqu'à 32 767 (bigint signé)
    return (episode << 48) | (scene << 32) | (beat << 16) | shot
```

Les faits fondateurs de l’univers (avant l’épisode 1) utilisent `episode = 0`. `decided_at` enregistre le moment de la décision (temps réel).

### Catalogue des événements (v1)

| Type | Payload (champs) | Effet sur les projections |
| --- | --- | --- |
| `EntityCreated` | `kind, slug, name, core{}` | Crée la fiche ; `core` = noyau d’identité |
| `CoreAttributeSet` | `attr, value` | Modifie le noyau. Exige approbation humaine |
| `SurfaceAttributeSet` | `attr, value` | Coiffure, saleté, humeur visible, etc. |
| `OutfitChanged` | `outfit_slug` | Tenue courante du personnage |
| `ConditionChanged` | `condition, body_part, side, visible, active` | Blessure, bandage, objet porté |
| `Moved` | `location_id, mark?` | Position courante dans un lieu |
| `PropTransferred` | `prop_id, from_ref, to_ref` | Détenteur ou lieu d’un accessoire |
| `PropTransformed` | `prop_id, into_slug, description` | Nouvelle forme ; l’ancienne reste dans l’historique |
| `FactDeclared` | `fact_id, statement, truth` | Fait du monde (vrai ou faux) |
| `KnowledgeGained` | `character_id, fact_id, belief` | Ce que croit un personnage |
| `RelationshipChanged` | `a, b, kind, value` | Arête typée (confiance, rivalité…) entre -1 et 1 |
| `EmotionSet` | `character_id, label, valence, arousal` | État émotionnel en début de scène |
| `ThreadOpened` | `thread_id, setup` | Promesse narrative à tenir |
| `ThreadPaidOff` | `thread_id, payoff` | Ferme le fil |
| `AnomalyRecorded` | `rule_id, description` | Exception assumée à une règle (ex. « sécheuse 7 ») |
| `EpisodePublished` | `episode_id` | Marque la fusion d’une branche dans `main` |
| `Retcon` | `supersedes, reason` | Remplace explicitement un événement antérieur |

Chaque payload est un modèle Pydantic dans `ledger/events.py`, discriminé par `type`. Ajouter un type = ajouter un modèle, un réducteur de projection et un test.

### Projections

- **`EntityState`** : `fold(events where subject_id = X and story_pos <= t and branch visible)`. Instantané stocké dans `entity_state_snapshots` à la fin de chaque épisode publié ; on rejoue depuis l’instantané le plus proche.
- **`RelationshipGraph`**, **`KnowledgeView`** (qui sait quoi), **`PropLocations`**, **`OpenThreads`** : même mécanique, réducteurs dédiés.
- Les réducteurs sont des fonctions pures `reduce(state, event) -> state`, testées par propriétés (hypothesis) : rejouer dans l’ordre donne toujours le même état.

### Branches

- `main` contient le canon publié. Chaque épisode crée `ep-<n>` à partir de `main` (`base_seq` = dernier `seq` de `main`).
- Une lecture sur `ep-<n>` voit les événements de `main` jusqu’à `base_seq`, plus ceux de la branche.
- **Fusion à la publication** : dans une transaction, pour chaque événement de la branche, vérifier qu’aucun événement de `main` postérieur à `base_seq` ne touche le même `(subject_id, attribut)` ; sinon statut `conflicted` et proposition de résolution à l’humain. Sans conflit, copier les événements dans `main` et émettre `EpisodePublished`.

### Cycle de vie d’un change set

1. **`proposed`** : un agent ou l’humain soumet `ops` (liste d’événements) contre `base_seq`.
2. **Validation automatique** : schéma Pydantic → entités référencées existantes → lint du canon → détection de conflit. Échec : `invalid`, avec un rapport lisible renvoyé à l’agent.
3. **`awaiting_approval`** si un op touche le noyau d’identité, la branche `main`, ou si une règle de lint de sévérité `blocker` a été marquée « assumée ». Sinon passage direct à `approved`.
4. **`applied`** : insertion des événements en transaction ; si `head_seq` de la branche a bougé et touche les mêmes sujets, `conflicted`.
5. **`rejected`** : décision humaine, avec raison.

### Règles de lint du canon

Les règles sont des données, stockées par univers (`config` en base, éditables dans la console) :

```yaml
rules:
  - id: gus-cannot-climb
    kind: forbidden_action        # vérifié par LLM sur le script
    subject: character:gus
    actions: [climb, jump onto shelf]
    severity: blocker
  - id: laundromat-six-dryers
    kind: stage_invariant         # vérifié contre le stage et le script
    location: location:laundromat
    statement: "There are exactly six dryers."
    severity: high
  - id: gus-height-ratio
    kind: proportion              # vérifié par perception sur les prises
    a: character:gus
    b: character:mira
    ratio: 0.6
    tolerance: 0.08
    severity: medium
  - id: mira-left-hand-bandage
    kind: derived                 # générée depuis ConditionChanged actif
    severity: high
```

Trois exécuteurs : `structured` (SQL et Python sur les projections), `llm` (Claude reçoit la règle et l’extrait de script, répond en JSON `{violated, evidence, confidence}`), `perception` (appliqué aux prises, section 15).

## 9. Schémas IR (Pydantic)

L’IR a trois niveaux (Story → Scene → Shot), plus les objets de génération et de QC. Ces modèles vivent dans `studio_core/ir/` ; ce sont les seuls objets que les agents produisent, que le compilateur consomme et que l’interface affiche. Ils sont exportés en JSON Schema puis en TypeScript par `scripts/export_schemas.py`.

```python
# studio_core/ir/base.py
from __future__ import annotations
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field

class IRModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    ir_version: Literal["1"] = "1"

class EntityRef(IRModel):
    entity_id: UUID
    slug: str                      # lisible dans les prompts et les logs

class StoryTime(IRModel):
    episode: int
    scene: int
    beat: int = 0
    shot: int = 0

# studio_core/ir/story.py
class DialogueLine(IRModel):
    line_id: str                   # "ep14.s2.l3", stable : clé de lignage
    speaker: EntityRef
    text: str
    delivery: str = ""             # "deadpan", "whispered"

class BeatIR(IRModel):
    beat_id: str
    purpose: Literal["hook", "setup", "turn", "payoff", "cliffhanger", "other"]
    summary: str
    location: EntityRef
    cast: list[EntityRef]
    dialogue: list[DialogueLine] = []
    proposed_events: list[dict] = []   # validés par ledger.events avant usage

class SceneIR(IRModel):
    scene_id: str
    location: EntityRef
    time_of_day: Literal["dawn", "day", "dusk", "night"]
    weather: str = ""
    beats: list[BeatIR]

class StoryIR(IRModel):
    episode_number: int
    title: str
    logline: str
    target_seconds: int = Field(ge=15, le=90)
    aspect: Literal["9:16", "16:9", "1:1"] = "9:16"
    scenes: list[SceneIR]
    threads_opened: list[str] = []
    threads_paid_off: list[str] = []

# studio_core/ir/shot.py
class Framing(StrEnum):
    ECU = "extreme_close_up"; CU = "close_up"; MCU = "medium_close_up"
    MS = "medium"; MWS = "medium_wide"; WS = "wide"; INSERT = "insert"

class CameraSpec(IRModel):
    framing: Framing
    yaw_deg: float = 0           # 0 = face au sujet principal
    pitch_deg: float = 0         # négatif = plongée
    lens_mm: float = 35
    move: Literal["static", "push_in", "pull_out", "pan_left", "pan_right",
                  "tilt_up", "tilt_down", "handheld", "orbit"] = "static"
    stage_camera_id: str | None = None   # caméra posée sur le Stage

class Placement(IRModel):
    entity: EntityRef
    mark: str | None = None      # nom de marque du Stage
    facing: Literal["camera", "left", "right", "away", "other"] = "camera"
    action: str = ""

class Predicate(IRModel):
    """Assertion vérifiable sur l'image ou le son."""
    predicate_id: str
    subject: EntityRef
    kind: Literal["present", "absent", "wears", "holds", "condition",
                  "at_mark", "left_of", "says", "expression"]
    value: str = ""              # "left_hand", "rain_outfit", "That's the sock…"
    severity: Literal["low", "medium", "high", "blocker"] = "high"

class ShotContract(IRModel):
    pre: list[Predicate] = []
    post: list[Predicate] = []
    invariants: list[Predicate] = []   # vrai pendant tout le plan

class ShotIR(IRModel):
    shot_id: str                 # "ep14.sh04"
    time: StoryTime
    duration_s: float = Field(gt=0.5, le=30)
    camera: CameraSpec
    location: EntityRef
    placements: list[Placement]
    dialogue: list[DialogueLine] = []
    description: str             # action visible, une ou deux phrases
    intent: str = ""             # ce que le spectateur doit ressentir ou ne pas voir
    contract: ShotContract = ShotContract()
    continuous_with_previous: bool = False

# studio_core/ir/generation.py
class RefRole(StrEnum):
    IDENTITY = "identity"; OUTFIT = "outfit"; DETAIL = "detail"; PROP = "prop"
    LOCATION_PLATE = "location_plate"; KEYFRAME = "keyframe"; STYLE = "style"
    CONTINUITY = "continuity"; VOICE = "voice"; MOTION = "motion"

class ReferenceItem(IRModel):
    asset_id: UUID
    sha256: str
    media: Literal["image", "video", "audio"]
    role: RefRole
    entity: EntityRef | None = None
    label: str                   # texte injecté dans le prompt ("Mira, three-quarter left")
    reason: str                  # pourquoi le planificateur l'a choisie (traçabilité)

class ReferencePackage(IRModel):
    items: list[ReferenceItem]   # l'ordre fixe @Image1, @Image2…
    planner_version: str
    dropped: list[str] = []      # candidats écartés et raison, pour le debug

class GenerationUnitIR(IRModel):
    unit_id: str                 # "ep14.uA"
    shot_ids: list[str]
    duration_s: int = Field(ge=4, le=30)
    aspect: Literal["9:16", "16:9", "1:1", "4:3", "3:4", "21:9"]
    shots: list[ShotIR]
    previous_unit_id: str | None = None   # pour une continuation

# studio_core/ir/qc.py
class DefectCode(StrEnum):
    ID_DRIFT = "ID_DRIFT"; ID_SWAP = "ID_SWAP"; MISSING_ENTITY = "MISSING_ENTITY"
    EXTRA_ENTITY = "EXTRA_ENTITY"; OUTFIT_MISMATCH = "OUTFIT_MISMATCH"
    CONTRACT_VIOLATION = "CONTRACT_VIOLATION"; PROP_WRONG = "PROP_WRONG"
    SPATIAL_MISMATCH = "SPATIAL_MISMATCH"; DIALOGUE_MISMATCH = "DIALOGUE_MISMATCH"
    WRONG_SPEAKER = "WRONG_SPEAKER"; LIPSYNC_OFFSET = "LIPSYNC_OFFSET"
    STYLE_DRIFT = "STYLE_DRIFT"; INTENT_MISMATCH = "INTENT_MISMATCH"
    ARTIFACT = "ARTIFACT"; DURATION_MISMATCH = "DURATION_MISMATCH"

class Defect(IRModel):
    code: DefectCode
    shot_id: str
    entity: EntityRef | None = None
    predicate_id: str | None = None
    t_start_ms: int
    t_end_ms: int
    severity: Literal["low", "medium", "high", "blocker"]
    confidence: float = Field(ge=0, le=1)
    evidence: dict               # frames, scores, transcription, réponse VLM
    description: str             # phrase lisible, aussi utilisée dans le prompt d'édition

class RepairStep(IRModel):
    operator: Literal["edit", "trim_continue", "redub", "regenerate_shot",
                      "regenerate_unit", "accept"]
    defect_codes: list[DefectCode]
    instruction: str             # ex. "Move the bandage to her left hand. Change nothing else."
    expected_cost_usd: float
    predicted_success: float

class RepairPlan(IRModel):
    take_id: UUID
    steps: list[RepairStep]
```

Règles : `extra="forbid"` partout (une sortie LLM avec un champ inconnu est rejetée), objets immuables, identifiants lisibles et stables (`ep14.sh04`) en plus des UUID de base de données. Tout changement de schéma incrémente `ir_version` et ajoute un convertisseur.

## 10. Couche fournisseurs

Chaque générateur est un adaptateur qui implémente la même interface. Le reste du code ne connaît ni URL, ni format de requête, ni nom de champ propre à un fournisseur.

### Interface

```python
# studio_core/providers/base.py
class JobState(StrEnum):
    QUEUED = "queued"; RUNNING = "running"; COMPLETED = "completed"; FAILED = "failed"

class JobHandle(BaseModel):
    backend_id: str
    provider_job_id: str
    submitted_at: datetime

class JobStatus(BaseModel):
    state: JobState
    error_code: str | None = None      # normalisé : content_policy, overloaded, invalid, rate_limited, unknown
    retryable: bool = False
    raw: dict = {}

class ProviderRequest(BaseModel):
    backend_id: str
    body: dict                         # requête exacte envoyée, stockée dans takes.request
    estimated_cost_usd: float
    request_hash: str                  # sha256 du JSON canonique (clés triées)

class VideoBackend(Protocol):
    backend_id: str                    # "meta.muse-video-2"
    def capabilities(self) -> ModelCapabilities: ...
    def build_generate(self, unit: GenerationUnitIR, refs: ResolvedReferences) -> ProviderRequest: ...
    def build_edit(self, source: ResolvedVideo, instruction: str, refs: ResolvedReferences) -> ProviderRequest: ...
    def build_continue(self, previous: ResolvedVideo, unit: GenerationUnitIR, refs: ResolvedReferences) -> ProviderRequest: ...
    async def submit(self, req: ProviderRequest) -> JobHandle: ...
    async def poll(self, handle: JobHandle) -> JobStatus: ...
    async def download(self, handle: JobHandle, dest: Path) -> Path: ...

class ImageBackend(Protocol):
    backend_id: str
    def capabilities(self) -> ModelCapabilities: ...
    async def generate(self, prompt: str, refs: ResolvedReferences, n: int, size: str) -> list[Path]: ...
    async def edit(self, image: Path, instruction: str, refs: ResolvedReferences) -> list[Path]: ...
```

`ResolvedReferences` transforme chaque `ReferenceItem` en URL présignée (R2, validité 2 h) ou en data URL base64 pour les petits fichiers. Les méthodes `build_*` sont pures et testées par snapshot ; seules `submit`, `poll` et `download` font du réseau.

### Adaptateur Muse Video 2 (Meta Model API)

| Élément | Valeur |
| --- | --- |
| Base et auth | `https://api.meta.ai/v1`, en-tête `Authorization: Bearer $META_MODEL_API_KEY` |
| Créer | `POST /v1/videos` en JSON (pas de multipart) ; réponse immédiate `status: "queued"` |
| Sonder | `GET /v1/videos/{id}` toutes les 10 à 20 s jusqu’à `completed` ou `failed` ; rendu typique 1 à 4 min |
| Télécharger | `GET /v1/videos/{id}/content` (MP4 H.264, 24 fps, AAC). **Copier tout de suite** : supprimé après 30 jours |
| Champs | `model: "muse-video-2.0"`, `prompt`, `reference_images` (≤ 20, `{image_url}` ou `{file_id}`), `reference_videos` (≤ 5), `reference_audios` (≤ 5, total ≤ 128 Mio, WAV conseillé), `previous_video`, `duration` (entier 4–30), `ratio`, `resolution: "720p"`, `safety_identifier` |
| Balises de prompt | `@Image1`, `@Video1`, `@Audio1`, sensibles à la casse, numérotées dans l’ordre des tableaux ; une balise sans média renvoie 400 |
| Édition | Passer la vidéo source dans `reference_videos` et décrire le changement |
| Continuation | `previous_video` ; la sortie ne contient que le nouveau clip, à raccorder soi-même ; copier la bande-son du clip précédent n’est pas supporté |
| Vidéos en entrée | MP4 ou MOV, taille exacte d’une sortie (9:16 = 720×1280), 24 fps exactement, sans rotation, ≥ 4 s par clip, ≤ 30 s au total |
| Absent | Pas de `seed`, pas de champ première image (passer l’image en référence) |
| Erreurs | 400 `content_policy_violation` ; `failed` avec `error.retryable` ; `service_overloaded` ; 429 |

Normalisation des vidéos d’entrée avant envoi :

```bash
ffmpeg -y -i in.mp4 -vf "scale=720:1280:force_original_aspect_ratio=decrease,pad=720:1280:(ow-iw)/2:(oh-ih)/2,fps=24" \
  -metadata:s:v rotate=0 -c:v libx264 -pix_fmt yuv420p -c:a aac out.mp4
```

Template du prompt (Jinja2, `compiler/dialects/muse_video.j2`), un bloc par plan de l’unité :

```jinja
{% for shot in unit.shots -%}
Shot {{ loop.index }}, {{ shot.start_s }}-{{ shot.end_s }}s: {{ shot.camera.framing | human }}{% if shot.camera.move != 'static' %}, {{ shot.camera.move | human }}{% endif %}.
{{ shot.description }}
{% for p in shot.placements %}{{ p.entity.slug | title }} {{ refs.tags_for(p.entity) }}{% if p.action %} {{ p.action }}{% endif %}. {% endfor %}
Setting: {{ refs.tags_for(shot.location) }}.
{% for line in shot.dialogue %}{{ line.speaker.slug | title }}{% if line.delivery %}, {{ line.delivery }}{% endif %}, voice {{ refs.voice_tag(line.speaker) }}: "{{ line.text }}"
{% endfor %}
{% endfor -%}
Style: {{ refs.tags_for_role('style') }}. Keep every character exactly as in their reference images.
```

### Autres adaptateurs

- **`FalMuseVideoBackend`** : mêmes entrées via `meta/muse-video-2/reference-to-video`, `continue-video` et `video-to-video` sur la file fal (client `fal-client`). Activé si l’API Meta est indisponible ou en quota.
- **`MetaMuseImageBackend`** : endpoints compatibles OpenAI Images (`/v1/images/generations`, `/v1/images/edits`), jusqu’à 10 images d’entrée, 1 à 10 sorties. Côtés multiples de 16, entre 262 144 et 4 608 000 pixels.
- **`SeedanceBackend`** (phase 2) : 30 images, 10 vidéos, 10 audios ; première et dernière image ; script multi-plans `Shot 1:`.
- **`FakeVideoBackend` / `FakeImageBackend`** : renvoient des fichiers de `tests/fixtures/media`, latence et échecs configurables (`fail_rate`, `error_code`), coût simulé. Obligatoires dans tous les tests.

### Registre de capacités

```yaml
# config/capabilities.yaml
models:
  meta.muse-video-2:
    kind: video
    adapter: studio_core.providers.meta_muse_video:MetaMuseVideoBackend
    model: muse-video-2.0
    max_ref_images: 20
    max_ref_videos: 5
    max_ref_audios: 5
    duration_s: {min: 4, max: 30}
    ratios: ["16:9", "9:16", "4:3", "3:4", "1:1", "21:9"]
    resolution: 720p
    fps: 24
    supports: {edit: true, continue: true, first_frame_param: false, last_frame: false, seed: false, audio_out: true}
    cost_usd_per_s: 0.16        # à confirmer ; 0,08 affiché sur fal pendant la promotion
    output_retention_days: 30
    concurrency: 4              # à calibrer selon les quotas
    prompt_dialect: muse_video
  fal.muse-video-2:
    extends: meta.muse-video-2
    adapter: studio_core.providers.fal_muse:FalMuseVideoBackend
  fake.video:
    kind: video
    adapter: studio_core.providers.fake:FakeVideoBackend
    max_ref_images: 20
    duration_s: {min: 4, max: 30}
    supports: {edit: true, continue: true, seed: true, audio_out: true}
    cost_usd_per_s: 0.0
```

Les scores d’évaluation par classe de plan (gros plan, deux personnages, plan large…) sont en base (`model_evals`) et non dans le YAML.

### BudgetGuard

- Avant chaque `submit` : `reserve(episode_id, estimated_cost)` dans une transaction avec `SELECT … FOR UPDATE` sur l’épisode. Refus si `spent + reserved + estimated > budget`. Exception `BudgetExceeded`, non retentable.
- Après le job : `settle(reservation_id, actual_cost)` écrit dans `cost_ledger`.
- Plafond quotidien global (`config/budgets.yaml`) en plus du plafond par épisode.
- Le guard est le seul chemin vers `submit` : les adaptateurs ne sont jamais appelés directement par le workflow.

## 11. Compilateur et planificateur de références

Le compilateur transforme une `StoryIR` approuvée en requêtes de fournisseurs, par une suite de passes pures et testées une par une. Il ne fait aucun appel réseau lui-même : il lit le ledger, l'index d'assets et le registre de capacités.

### Passes, dans l'ordre

1. **`lower_story`** : `StoryIR` → liste de `ShotIR` (via l'agent cinématographe, section 14), avec `StoryTime` et durées dont la somme respecte `target_seconds` ± 2 s.
2. **`derive_contracts`** : pour chaque plan, lire `EntityState` des personnages présents à `story_pos` et générer les prédicats : conditions visibles actives (`condition`), tenue (`wears`), accessoires détenus (`holds`), répliques (`says`), présence (`present`).
3. **`lint_shots`** : règles du canon sur les plans (ex. nombre de sécheuses contre le Stage).
4. **`group_units`** : regrouper en `GenerationUnitIR` (algorithme ci-dessous).
5. **`plan_references`** : un `ReferencePackage` par unité (algorithme ci-dessous).
6. **`route`** : choisir le back end par unité (phase 2 : le plus fiable sur la classe de plan d'après `model_evals`, à coût borné ; MVP : celui de la configuration).
7. **`emit`** : appeler `backend.build_generate(unit, refs)` et calculer la clé de cache.
8. **`cache_lookup`** : si `artifacts[cache_key]` existe avec une prise approuvée, réutiliser sans générer.

### Regroupement en unités

```python
def group_units(shots: list[ShotIR], caps: ModelCapabilities) -> list[GenerationUnitIR]:
    units, current = [], []
    for shot in shots:
        same_place = current and shot.location == current[-1].location
        same_cast = current and cast(shot) <= cast_union(current) | {at_most_one_new}
        fits = sum(s.duration_s for s in current) + shot.duration_s <= caps.duration_s.max
        if current and not (same_place and same_cast and fits and len(current) < 5):
            units.append(make_unit(current, caps))
            current = []
        current.append(shot)
    if current:
        units.append(make_unit(current, caps))
    return units
# make_unit arrondit la durée à l'entier supérieur, au minimum caps.duration_s.min
```

### Planificateur de références (MVP, à règles)

```python
def plan_references(unit, caps, index, ledger) -> ReferencePackage:
    budget_img = caps.max_ref_images
    chosen: list[ReferenceItem] = []
    # 1. Contraintes dures, dans cet ordre de priorité
    for entity in characters_in(unit):                       # triés par temps d'écran décroissant
        state = ledger.entity_state(entity, unit.story_pos)
        cam_yaws = [yaw_to_entity(s.camera, entity) for s in unit.shots if entity in s]
        chosen += index.anchors(entity, outfit=state.outfit, limit=1)                       # ancre de face
        chosen += index.nearest_views(entity, yaws=cam_yaws, outfit=state.outfit, limit=1)  # vue la plus proche
        for cond in state.visible_conditions:                                             # bandage, cicatrice
            chosen += index.detail(entity, cond, limit=1)
    for prop in props_in(unit):
        chosen += index.anchors(prop, limit=1)
    chosen += plates_for(unit, limit=2)                       # plaques de point de vue (phase 3) ou ancre du lieu
    if unit.shots[0].continuous_with_previous:
        chosen.append(last_frame_of(previous_approved_take(unit)))
    chosen += index.style_anchor(limit=1)
    # 2. Complément par score tant qu'il reste des places
    candidates = index.candidates(unit) - chosen
    for item in sorted(candidates, key=lambda c: score(c, unit), reverse=True):
        if len(chosen) >= budget_img - 2:                     # garder 2 places de marge
            break
        if not leaks_attributes(item, chosen):                # pas deux tenues pour le même perso
            chosen.append(item)
    # 3. Audio : une voix par locuteur de l'unité (max caps.max_ref_audios)
    voices = [index.voice(spk) for spk in speakers_in(unit)][: caps.max_ref_audios]
    return ReferencePackage(items=dedupe(chosen)[:budget_img] + voices, planner_version="rules-1")

def score(c, unit) -> float:
    return (0.5 * angle_match(c, unit) + 0.3 * c.approval_rate + 0.2 * recency(c)) * (0 if c.role == "negative" else 1)
```

En phase 3, `score` est remplacé par une politique apprise (Thompson sampling sur des packages candidats ; récompense = score QC × acceptation humaine). Les contraintes dures restent.

### Clé de cache et graphe de construction

```python
def cache_key(kind: str, inputs: dict) -> str:
    # inputs : ir (JSON canonique), sha256 de chaque référence, backend_id, version du modèle,
    #          paramètres, version du template de prompt, version du planificateur
    return sha256(json.dumps({"kind": kind, **inputs}, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
```

Chaque artefact enregistre ses parents dans `artifact_edges` (réplique → audio → unité → plan → épisode → export). Modifier une réplique invalide uniquement ses descendants : `buildgraph.invalidate(key)` retourne l'ensemble des unités à reconstruire.

## 12. Orchestration Temporal

Un épisode est un `EpisodeBuildWorkflow` de longue durée (des heures à des jours) qui enchaîne des activités et attend trois signaux humains. Chaque unité de génération est un workflow enfant `GenerateUnitWorkflow` ; son cycle de prises est décrit à la section 13.

*Diagram: Trois portes humaines ; tout le reste est rejouable par Temporal (EpisodeBuildWorkflow · 8 activités, 3 portes, 1 groupe de workflows enfants)*

Une révision à une porte relance l’étape précédente avec les notes de l’humain ; à la porte finale, seules les unités des plans cités sont regénérées (le cache sert le reste).

### Squelette du workflow parent

```python
# services/worker/workflows/episode_build.py
@workflow.defn
class EpisodeBuildWorkflow:
    def __init__(self) -> None:
        self.gates: dict[str, GateDecision | None] = {"script": None, "animatic": None, "final": None}
        self.phase = "planning"

    @workflow.signal
    def gate(self, name: str, decision: GateDecision) -> None:  # {approve: bool, notes: str, shot_keys: list[str]}
        self.gates[name] = decision

    @workflow.query
    def status(self) -> dict:
        return {"phase": self.phase, "gates": self.gates}

    @workflow.run
    async def run(self, episode_id: str) -> str:
        notes = ""
        while True:                                            # porte 1
            self.phase = "planning"
            story = await act(plan_story, episode_id, notes, timeout=10 * MIN)
            await act(validate_story, episode_id, story, timeout=2 * MIN)
            decision = await self._wait_gate("script")
            if decision.approve:
                break
            notes = decision.notes
        notes = ""
        while True:                                            # porte 2
            self.phase = "blocking"
            await act(lower_and_block, episode_id, notes, timeout=10 * MIN)
            await act(build_animatic, episode_id, timeout=20 * MIN)
            decision = await self._wait_gate("animatic")
            if decision.approve:
                break
            notes = decision.notes
        redo: list[str] = []
        while True:                                            # porte 3
            self.phase = "generating"
            units = await act(compile_units, episode_id, redo, timeout=5 * MIN)
            await asyncio.gather(*[
                workflow.execute_child_workflow(GenerateUnitWorkflow.run, u, id=f"unit-{u}")
                for u in units
            ])
            self.phase = "final_review"
            await act(assemble_episode, episode_id, timeout=30 * MIN)
            decision = await self._wait_gate("final")
            if decision.approve:
                break
            redo = decision.shot_keys
        self.phase = "publishing"
        await act(publish_episode, episode_id, timeout=5 * MIN)
        return "published"

    async def _wait_gate(self, name: str) -> GateDecision:
        self.gates[name] = None
        await workflow.wait_condition(lambda: self.gates[name] is not None)
        return self.gates[name]
```

- `act` est un petit helper qui appelle `workflow.execute_activity` avec la `RetryPolicy` du diagramme ci-dessus et `non_retryable_error_types=["BudgetExceeded", "ContentPolicyViolation", "InvalidIR"]`.
- `BudgetExceeded` dans un enfant arrête tout l’épisode : statut `paused_budget`, visible dans la console, reprise possible après hausse du budget (signal `resume`).
- Le parallélisme des enfants est limité par un sémaphore dans l’activité `submit_take` (valeur `concurrency` du registre), pas dans le workflow.
- Chaque mise à jour d’état écrite en base par une activité publie un événement SSE (`workflow.progress`) via Postgres `NOTIFY` écouté par l’API.

## 13. Cycle de vie d’une prise

Une prise (`takes.status`) suit une machine à états stricte, implémentée dans `studio_core/production/take_state.py` : toute transition non listée lève une exception. Une réparation ne modifie jamais une prise ; elle crée une prise enfant qui repart de `queued`.

*Diagram: Une prise finit acceptée, rejetée, abandonnée ou remplacée par sa réparation (machine à états d'une prise · 14 états, 4 fins possibles)*

| État | Condition d’entrée | Écrit avant la transition |
| --- | --- | --- |
| `queued` | Prise créée par `compile_units` ou une réparation | `request`, `request_hash`, `parent_take_id` |
| `submitted` | `BudgetGuard.reserve` OK et `submit` a répondu | `provider_job_id`, `submitted_at`, réservation |
| `budget_blocked` | Réservation refusée | Raison ; l’épisode passe en `paused_budget` |
| `running` | Premier sondage avec état `queued` ou `running` côté fournisseur | — |
| `provider_failed` | Job `failed` | `error` normalisé, `attempts + 1` |
| `abandoned` | Erreur non retentable ou 3 échecs | Libération de la réservation |
| `stored` | MP4 téléchargé, haché, copié dans R2 | `output_asset_id`, `cost_usd`, règlement du coût |
| `perceiving` | Activité de perception démarrée | — |
| `failed_qc` | Au moins un défaut `high` ou `blocker` au-dessus de son seuil | `qc_checks`, `defects` |
| `needs_review` | Incertitude, escalade, ou audit aléatoire | `take_confidence` |
| `accepted` | Confiance ≥ seuil sans défaut bloquant, ou verdict humain | Mise à jour de `shots.status` en `candidate` |
| `repairing` | Plan de réparation choisi | Ligne `repairs` |
| `rejected` | Verdict humain | Ligne `reviews` |
| `superseded` | Prise enfant créée, ou meilleure prise acceptée pour la même unité | Lien vers la remplaçante |

Règle de sélection : si plusieurs prises d’une unité sont acceptées, celle de plus forte `take_confidence` devient la prise retenue des plans de l’unité ; les autres passent en `superseded`. Tous les changements d’état publient un événement SSE `take.updated`.

### Squelette du workflow enfant

```python
# services/worker/workflows/generate_unit.py
@workflow.defn
class GenerateUnitWorkflow:
    @workflow.run
    async def run(self, unit_id: str) -> str:
        cfg = await act(load_unit_config, unit_id, timeout=30 * SEC)        # max_takes, max_depth, backend
        takes_started = 0
        queue: list[str] = [await act(create_take, unit_id, "generate", None, timeout=30 * SEC)]
        while queue:
            take_id = queue.pop(0)
            takes_started += 1
            await act(submit_take, take_id, timeout=2 * MIN)                  # BudgetGuard + submit
            await act(poll_until_done, take_id, timeout=20 * MIN, heartbeat=30 * SEC)
            await act(store_output, take_id, timeout=5 * MIN)                 # télécharge, hache, copie R2
            verdict = await act(perceive_take, take_id, timeout=15 * MIN)     # qc_checks, defects, confiance
            if verdict.status == "accepted":
                await act(select_take, unit_id, take_id, timeout=30 * SEC)
                return take_id
            if verdict.status == "needs_review":
                return take_id                                                # la file de revue reprend la main
            plan = await act(plan_repair, take_id, timeout=5 * MIN)
            if plan.escalate or takes_started >= cfg.max_takes:
                await act(mark_needs_review, take_id, timeout=30 * SEC)
                return take_id
            for step in plan.steps:
                queue.append(await act(create_take, unit_id, step.operator, take_id, timeout=30 * SEC))
        return "exhausted"
```

Une prise `provider_failed` retentable est resoumise par l’activité `poll_until_done` elle-même (même prise, `attempts + 1`) ; une erreur non retentable fait passer la prise en `abandoned` et l’activité lève une erreur non retentable qui remonte au parent.

## 14. Agents IA

Un agent showrunner (Claude Opus) planifie et propose ; des agents spécialistes plus petits vérifient ; aucun agent n’écrit l’état directement. Tous passent par des outils typés et leurs sorties sont validées par Pydantic.

### Agents et modèles

| Agent | Modèle | Entrée | Sortie validée |
| --- | --- | --- | --- |
| Showrunner | `claude-opus-5-5` | Intention, context pack, historique du chat | `StoryIR` + `ChangeSet` proposé |
| Cinématographe | `claude-sonnet-5-5` | `StoryIR`, Stage (marques), style de la série | Liste de `ShotIR` |
| Continuité | `claude-sonnet-5-5` | Script + règles `llm` du lint + états d’entités | Liste de violations `{rule_id, evidence, confidence}` |
| Dialogue | `claude-sonnet-5-5` | Répliques + fiches de voix des personnages | Répliques révisées + justification |
| Juge QC | `claude-haiku-5-5` (vision) | Frames échantillonnées + prédicats | `{predicate_id, verdict, frame_index, confidence}` |
| Rédacteur d’édition | `claude-sonnet-5-5` | Défauts d’une prise | Instruction d’édition courte et précise |

Les noms de modèles sont dans la configuration (`AGENT_MODELS`), jamais en dur.

### Outils du showrunner (tool use Anthropic)

| Outil | Paramètres | Retour |
| --- | --- | --- |
| `get_entity_state` | `entity_slug, at: StoryTime, branch` | État projeté (noyau, surface, tenue, conditions, lieu) |
| `who_knows` | `fact_id` | Personnages et croyance |
| `open_threads` | `before_episode?` | Fils ouverts avec leur épisode d’origine |
| `props_at` | `location_slug, at` | Accessoires et détenteurs |
| `search_canon` | `query, k` | Recherche plein texte et vectorielle sur bible, résumés et événements |
| `list_rules` | `subject?` | Règles de lint applicables |
| `episode_summary` | `episode_number` | Résumé versionné |
| `submit_story_ir` | `story_ir: StoryIR` | Rapport de validation (schéma + lint) |
| `propose_change_set` | `summary, ops: list[Event]` | Identifiant et statut du change set |

Les outils de lecture sont des fonctions de `ledger` exposées tel quel ; les deux outils d’écriture ne font que *proposer*.

### Boucle d’exécution d’un agent

1. Construire le context pack (ci-dessous) et le prompt système depuis `agents/prompts/<agent>.md` (Jinja2).
2. Appeler l’API Anthropic avec les outils ; exécuter les appels d’outils ; itérer jusqu’à `end_turn` ou 12 tours maximum.
3. Valider la sortie finale avec Pydantic. En cas d’erreur, renvoyer l’erreur exacte à l’agent ; 3 tentatives maximum, puis échec visible dans la console.
4. Journaliser chaque appel dans Langfuse (prompt, outils, tokens, coût, latence) avec `episode_id` en métadonnée.
5. Mettre la bible de l’univers et les règles en tête du prompt avec cache de prompt, pour réduire coût et latence.

### Context pack

```python
def build_context_pack(task: AgentTask, budget_tokens: int = 5000) -> ContextPack:
    parts = [
        series_format(task.series),                          # toujours
        rules_for(task.entities),                            # toujours
        states_at(task.entities, task.story_time),           # toujours
        open_threads(limit=10),
        last_episode_summaries(n=3),
        relationships_among(task.entities),
        knowledge_of(task.entities, relevant_to=task.query),
        search_canon(task.query, k=8),                       # complément
    ]
    return truncate_by_priority(parts, budget_tokens)       # l'ordre de la liste = priorité
```

### Squelette du prompt système du showrunner

```markdown
You are the showrunner of the animated series "{{ series.name }}".
Your job: turn the creator's intent into a StoryIR for episode {{ n }} that respects canon.

Hard rules
- Canon is only what the tools return. Never invent past events; query them.
- Every new fact you introduce must appear as an event in propose_change_set.
- Identity-core attributes never change unless the creator explicitly asks.
- Target {{ target_seconds }} s, {{ aspect }}, 4 beats: hook (0-3 s), setup, turn, cliffhanger or payoff.
- If the intent conflicts with canon, say so and offer two options; do not silently resolve it.

Format
- Call submit_story_ir with valid JSON. Fix every validation error you get back.
- Then call propose_change_set. Then reply to the creator in 3 sentences max, in their language.

Canon context
{{ context_pack }}
```

### Chat dans la console

Le chat est un flux SSE (`POST /chat`) ; chaque réponse peut contenir des cartes : aperçu de `StoryIR`, diff de change set (+ / − par événement), boutons Approuver / Modifier / Rejeter. Un message envoyé avec une sélection (plan, prise, entité) reçoit cette sélection dans son contexte.

## 15. Perception, QC et réparation

Après chaque prise, la perception relit l’image et le son, les compare à l’IR attendue et produit des `Defect` typés. Le planificateur de réparation choisit ensuite l’opérateur le moins cher qui a une bonne chance de corriger.

### Pipeline de perception d’une prise

1. **Normaliser** : sonder le MP4 (durée, fps, résolution) ; `DURATION_MISMATCH` si l’écart dépasse 0,5 s.
2. **Découper** : PySceneDetect trouve les coupes ; aligner les segments sur les plans de l’unité (programmation dynamique sur les durées prévues).
3. **Échantillonner** : 2 images par seconde, plus la première et la dernière de chaque plan.
4. **Détecter et suivre** (Modal GPU) : Grounding DINO avec les descriptions courtes des entités présentes (« small rust-orange vending machine robot »), puis SAM 2 pour masques et pistes.
5. **Identité** : embedding DINOv2 de chaque crop ; similarité cosinus au centroïde des ancres de chaque personnage (MVP), puis tête apprise (phase 2). Assignation par algorithme hongrois entre pistes et personnages attendus. Courbe de dérive par personnage.
6. **Prédicats** : pour chaque prédicat du contrat non couvert par une mesure, une question au juge VLM avec 3 à 6 images, réponse JSON stricte.
7. **Audio** : WhisperX transcrit avec horodatage par mot ; distance d’édition normalisée avec chaque réplique attendue ; pyannote attribue les segments aux voix de référence.
8. **Intention** : une question au juge sur `intent` (« la créature doit rester non identifiable »).
9. **Agréger** : écrire `qc_checks` (une ligne par mesure) et `defects` ; calculer `take_confidence` = probabilité calibrée que l’humain accepte.

### Taxonomie des défauts

| Code | Détection | Seuil par défaut (à calibrer) | Opérateurs, par ordre de préférence |
| --- | --- | --- | --- |
| `ID_DRIFT` | Similarité d’identité sous le seuil sur ≥ 1 s | cos < 0,80 | `trim_continue` si la dérive est tardive ; sinon `regenerate_unit` avec un autre package |
| `ID_SWAP` | Assignation hongroise contradictoire avec le placement attendu | — | `regenerate_unit` |
| `MISSING_ENTITY` | Personnage attendu absent de toutes les pistes | — | `regenerate_shot` |
| `EXTRA_ENTITY` | Piste sans correspondance avec un score élevé de « personnage » | conf > 0,6 | `edit` (« remove … ») |
| `OUTFIT_MISMATCH` | Juge VLM sur `wears` | conf > 0,7 | `edit` |
| `CONTRACT_VIOLATION` | Juge VLM ou mesure sur un prédicat | conf > 0,7 | `edit` |
| `PROP_WRONG` | Grounding DINO + juge | conf > 0,7 | `edit` |
| `SPATIAL_MISMATCH` | Positions relatives (profondeur + boîtes) contraires au placement | — | `regenerate_shot` avec plaque |
| `DIALOGUE_MISMATCH` | Distance d’édition normalisée | > 0,15 | `redub` ; sinon `regenerate_shot` |
| `WRONG_SPEAKER` | Locuteur pyannote ≠ locuteur attendu | — | `redub` |
| `LIPSYNC_OFFSET` | Décalage audio-vidéo mesuré (phase 2) | > 120 ms | `redub` |
| `STYLE_DRIFT` | Similarité à l’ancre de style | cos < 0,75 | `regenerate_unit` |
| `INTENT_MISMATCH` | Juge VLM sur `intent` | conf > 0,7 | `edit` |
| `ARTIFACT` | Juge VLM (membres, morphing, texte illisible) | conf > 0,8 | `edit` ; sinon `regenerate_shot` |
| `DURATION_MISMATCH` | Sonde FFmpeg | > 0,5 s | découpe au montage |

### Planificateur de réparation

```python
def plan_repair(take, defects, caps, outcomes, budget_left) -> RepairPlan:
    blocking = [d for d in defects if d.severity in ("high", "blocker") and d.confidence >= THRESH[d.code]]
    if not blocking:
        return RepairPlan(take_id=take.id, steps=[RepairStep(operator="accept", ...)])
    steps = []
    for group in group_by_preferred_operator(blocking):          # une édition peut corriger plusieurs défauts
        options = [op for op in OPERATORS_FOR[group.codes] if caps.supports(op)]
        best = min(options, key=lambda op: expected_cost(op, take) / max(outcomes.success_rate(op, group.codes, caps.model), 0.05))
        steps.append(RepairStep(operator=best, defect_codes=group.codes,
                                instruction=edit_writer(group) if best == "edit" else "",
                                expected_cost_usd=expected_cost(best, take),
                                predicted_success=outcomes.success_rate(best, group.codes, caps.model)))
    if sum(s.expected_cost_usd for s in steps) > budget_left or take.repair_depth >= MAX_REPAIR_DEPTH:
        return escalate_to_human(take, defects)                  # file de revue
    return RepairPlan(take_id=take.id, steps=steps)
```

- `MAX_REPAIR_DEPTH = 2` et `MAX_TAKES_PER_UNIT = 4` au départ (à calibrer).
- `success_rate` vaut 0,5 tant qu’il y a moins de 10 observations, puis la moyenne bayésienne (Beta(1,1)) des résultats.
- Une instruction d’édition est courte, décrit un seul changement et se termine par « Change nothing else. »
- `trim_continue` : couper la prise au dernier instant sain (courbe de dérive), extraire la dernière image, normaliser, puis `build_continue` pour la durée manquante (≥ 4 s, contrainte du fournisseur).
- Chaque réparation crée une nouvelle `Take` dont `parent_take_id` pointe vers la source, et repasse dans la perception.

### Calibration et apprentissage (phase 2-3)

- Chaque verdict humain sur une prise donne une paire (`take_confidence`, accepté ou non). Une régression isotone recalibre `take_confidence` chaque nuit.
- Seuil d’envoi en revue : `take_confidence < 0,85` (à calibrer), plus 10 % d’audit aléatoire parmi les prises au-dessus.
- La tête d’identité (perte triplet sur crops approuvés et rejetés) est ré-entraînée chaque semaine dès 200 crops labellisés par personnage.
- Garde-fou de dérive : une image approuvée n’entre dans la capsule que si sa similarité au centroïde des ancres dépasse 0,85 ; les ancres ne sont jamais remplacées automatiquement.

## 16. API backend

L’API FastAPI est fine : chaque route appelle une fonction de `studio_core` ou démarre ou signale un workflow Temporal. Toutes les routes sont préfixées par `/api/v1`, renvoient du JSON typé par Pydantic, et l’OpenAPI génère le client TypeScript.

| Méthode | Chemin | Rôle |
| --- | --- | --- |
| GET, POST | `/universes` | Lister, créer un univers |
| GET, PATCH | `/universes/{id}` | Lire, modifier bible et style |
| GET, POST | `/universes/{id}/entities` | Lister (filtre `kind`), créer une entité via change set |
| GET | `/entities/{id}` | Golden record avec provenance par attribut |
| GET | `/entities/{id}/state?episode=&scene=&beat=&branch=` | État projeté à un instant de l’histoire |
| GET | `/entities/{id}/history` | Événements de l’entité, du plus récent au plus ancien |
| GET, POST | `/entities/{id}/capsule` | Items de capsule ; ajouter une référence (statut `candidate`) |
| POST | `/capsule-items/{id}/approve` | Approuver, marquer ancre (`is_anchor`) |
| GET | `/universes/{id}/events?branch=&subject=&from_pos=&to_pos=` | Requête du ledger, paginée par `seq` |
| GET, PUT | `/universes/{id}/rules` | Règles de lint (YAML) |
| GET, POST | `/change-sets` | Lister (filtre `status`), proposer |
| POST | `/change-sets/{id}/approve`, `/reject` | Décision humaine |
| GET, POST | `/series/{id}/episodes` | Lister, créer un épisode (crée la branche `ep-<n>`) |
| GET | `/episodes/{id}` | Épisode, statut, budget, `StoryIR` |
| POST | `/episodes/{id}/build` | Démarrer `EpisodeBuildWorkflow` |
| POST | `/episodes/{id}/gates/{gate}` | Signal de porte : `script`, `animatic`, `final` avec `{decision, notes}` |
| POST | `/episodes/{id}/cancel` | Annuler le workflow |
| GET | `/episodes/{id}/shots` | Plans avec statut, prise retenue, contrat |
| PATCH | `/shots/{id}` | Modifier un plan (crée une nouvelle version d’IR, invalide les descendants) |
| GET | `/shots/{id}/takes` | Prises avec QC, défauts, coût, lignage |
| GET | `/takes/{id}` | Détail d’une prise : requête exacte, références, sorties |
| POST | `/takes/{id}/notes` | Note datée sur l’image (`t_ms, x, y, text`) → défaut manuel → réparation |
| GET | `/review-queue` | Items en attente, triés par priorité puis ancienneté |
| POST | `/reviews` | Verdict `{item_type, item_id, verdict, reasons[], note}` |
| POST | `/assets/uploads` | URL présignée d’upload ; le hash est vérifié à la finalisation |
| POST | `/assets/uploads/{id}/complete` | Finaliser, dédupliquer par SHA-256 |
| GET | `/assets/{id}/url` | URL présignée de lecture |
| GET, PUT | `/stages/{id}` | Stage, marques, caméras |
| POST | `/stages/{id}/plates` | Enregistrer une plaque rendue par le navigateur |
| POST | `/chat` | Message au showrunner ; réponse en SSE |
| GET | `/stream?episode_id=` | SSE : progression des workflows, nouvelles prises, items de revue |
| GET | `/costs?episode_id=&from=&to=` | Dépenses par fournisseur et par épisode |
| GET | `/health` | Base, stockage, Temporal, fournisseurs configurés |

### Conventions

- Erreurs au format RFC 9457 (`application/problem+json`) avec un `code` stable (`budget_exceeded`, `change_set_conflict`, `invalid_ir`).
- Pagination par curseur (`cursor`, `limit` ≤ 200).
- Toute mutation accepte un en-tête `Idempotency-Key`.
- Les événements SSE ont un type (`take.updated`, `review.added`, `workflow.progress`, `chat.delta`) et un payload typé exporté dans `ts-types`.

## 17. Interface utilisateur

La console est une application Next.js avec un panneau de chat permanent à droite, contextualisé par la sélection. Le centre n’est ni un chat ni une timeline : c’est l’épisode comme plan vivant, avec le monde à côté.

### Pages

| Route | Contenu | Composants clés |
| --- | --- | --- |
| `/` | Univers et séries, dépenses du mois, file de revue en attente | `UniverseCard`, `CostBadge` |
| `/u/[universe]/story` | Carte de l’histoire : épisodes × fils × personnages en couloirs ; fils ouverts en couleur | `StoryMap`, `ThreadLane` |
| `/u/[universe]/canon` | Liste des entités par type ; recherche | `EntityTable` |
| `/u/[universe]/canon/[entity]` | Golden record, provenance, capsule (grille d’images, ancres marquées), historique, curseur de temps d’histoire | `GoldenRecord`, `CapsuleGrid`, `WorldTimeScrubber` |
| `/u/[universe]/rules` | Éditeur YAML des règles avec validation | `RulesEditor` |
| `/u/[universe]/stages/[stage]` | Stage 3D : marques, caméras, plaques | `StageEditor` |
| `/e/[episode]` | Bande de plans : une carte par plan (vignette, IR, contrat, statut, coût) ; lecteur de l’assemblage ; portes | `ShotStrip`, `ShotCard`, `GateBar`, `EpisodePlayer` |
| `/e/[episode]/shot/[shot]` | Prises côte à côte, courbes d’identité, défauts sur la timeline, requête exacte, références utilisées | `TakeCompare`, `DriftChart`, `DefectTrack`, `LineageDrawer` |
| `/review` | File de revue : un item à la fois, ancres à gauche, prise à droite | `ReviewItem`, `ReasonChips` |
| `/change-sets` | Diffs de canon en attente | `ChangeSetDiff` |
| `/costs` | Dépenses par jour, fournisseur, épisode | `CostTable` |

### File de revue (raccourcis clavier)

| Touche | Action |
| --- | --- |
| `A` | Accepter |
| `R` | Rejeter (ouvre les chips de raison ; `1` à `9` les cochent) |
| `F` | « À réparer » : ouvre la note datée |
| `Espace` | Lecture / pause |
| `←` `→` | Image précédente / suivante |
| `J` `K` | Item précédent / suivant |

Cibles : une décision en moins de 10 secondes pour un cas simple ; aucune souris nécessaire.

### Stage 3D (phase 3)

- `@react-three/fiber` avec un modèle glTF du lieu (boîte grise acceptable), une grille, l’échelle en mètres.
- Marques : sphères nommées déplaçables (`TransformControls`), enregistrées dans `stages.marks`.
- Personnages : capsules (cylindre + sphère) à la bonne hauteur relative, couleur de la palette du personnage, étiquette.
- Caméras : `PerspectiveCamera` par plan, focale en mm, vue « à travers l’objectif » au ratio 9:16.
- Plaque : rendu hors écran au ratio de sortie (720×1280), export PNG, upload, enregistrement comme référence `location_plate` liée à `stage_camera_id`.
- Le Stage écrit des marques et des caméras, jamais d’événements du canon directement.

### Notes de réalisation

- Thème sombre par défaut (travail sur l’image), contrastes AA.
- Les vidéos se lisent via URL présignée ; les vignettes sont générées au téléchargement de la prise (image du milieu de chaque plan).
- Mises à jour en direct par `EventSource` sur `/stream` ; TanStack Query invalide les clés concernées à chaque événement SSE.
- État de sélection global (Zustand) : `{episodeId, shotId, takeId, entityId}`, envoyé avec chaque message de chat.

## 18. Post-production et export

L’assemblage est entièrement automatique et reproductible : une timeline OpenTimelineIO décrit l’épisode, FFmpeg la rend. Aucune opération manuelle n’est nécessaire pour exporter.

### Étapes de l’activité `assemble_episode`

1. **Construire la timeline OTIO** : pour chaque plan, la prise approuvée de son unité, avec `in` et `out` issus du découpage (section 15). Piste vidéo, piste dialogue, piste ambiance. Sauvegarder `episode.otio` comme asset (export possible vers un monteur externe).
2. **Rendre la vidéo** : découper chaque segment (`-ss`/`-to` avec réencodage pour des coupes à l’image près), concaténer (demuxer `concat`).
3. **Remplacer l’audio des plans re-doublés** : mixer la piste `redub` sur l’intervalle du plan avec fondus de 20 ms.
4. **Normaliser le son** : mesure avec pyloudnorm puis filtre `loudnorm` en deux passes ; cible −14 LUFS intégré, crête vraie ≤ −1 dBTP (valeurs usuelles des plateformes, configurables).
5. **Upscaler** 720×1280 vers 1080×1920 (fal ou Real-ESRGAN sur Modal).
6. **Sous-titres** : texte = script (jamais la transcription) ; minutage = alignement WhisperX sur l’audio final. ASS avec style de la série, 2 lignes maximum, 32 caractères par ligne, hors des zones occupées par l’interface des applications (bas de l’écran et colonne de droite).
7. **Variantes d’accroche** : 3 versions des 2 premières secondes (prise alternative, autre cadrage, ouverture sur le moment fort) ; même corps d’épisode.
8. **Exporter** selon les profils ci-dessous et calculer la clé de cache de chaque fichier.

### Profils d’export (`post/presets.py`)

| Profil | Conteneur | Vidéo | Audio | Sous-titres |
| --- | --- | --- | --- | --- |
| `vertical_master` | MP4, `+faststart` | H.264 High, 1080×1920, 24 fps, CRF 18, yuv420p | AAC 48 kHz 192 kb/s | Incrustés |
| `vertical_clean` | MP4 | Idem | Idem | Fichier SRT séparé |
| `review_proxy` | MP4 | H.264, 540×960, CRF 28, preset veryfast | AAC 128 kb/s | Incrustés |
| `timeline` | OTIO + médias | Références aux assets | — | SRT |

Commande de rendu final type :

```bash
ffmpeg -y -i assembled.mp4 -vf "subtitles=ep14.ass" \
  -c:v libx264 -profile:v high -preset veryfast -crf 18 -pix_fmt yuv420p -r 24 \
  -c:a aac -b:a 192k -ar 48000 -af "loudnorm=I=-14:TP=-1:LRA=11:measured_I=...:measured_TP=...:measured_LRA=...:measured_thresh=..." \
  -movflags +faststart ep14_vertical_master.mp4
```

## 19. Sécurité, budgets, observabilité et tests

Le système dépense de l’argent de façon autonome : les garde-fous de coût et la traçabilité sont des fonctionnalités de premier rang, testées comme le reste.

### Sécurité

- **Secrets** uniquement en variables d’environnement (`META_MODEL_API_KEY`, `FAL_KEY`, `ANTHROPIC_API_KEY`, `ELEVENLABS_API_KEY`, `MODAL_TOKEN_*`, `S3_*`, `DATABASE_URL`, `TEMPORAL_*`). `.env.example` liste les noms, jamais les valeurs. Aucun secret dans les logs : filtre structlog sur les clés connues.
- **URLs présignées** d’une durée de 2 h pour les références envoyées aux fournisseurs ; le bucket n’est jamais public.
- **Auth** : Auth.js côté web, JWT court vérifié par l’API ; liste blanche d’e-mails en MVP.
- **`safety_identifier`** envoyé à Meta : hash stable de l’identifiant utilisateur, jamais l’e-mail.
- **Données fournisseurs** : Muse Video 2 n’est pas couvert par la rétention zéro ; ne jamais envoyer d’images de personnes réelles ni de données personnelles en référence.
- **Contenus refusés** : Meta bloque notamment les célébrités et les personnages iconiques des grands studios. Un `content_policy_violation` n’est jamais retenté tel quel : il crée un défaut visible.

### Budgets

| Garde-fou | Valeur initiale (à calibrer) | Où |
| --- | --- | --- |
| Budget par épisode | 50 $ | `episodes.budget_usd` |
| Plafond quotidien global | 150 $ | `config/budgets.yaml` |
| Prises par unité | 4 | `MAX_TAKES_PER_UNIT` |
| Profondeur de réparation | 2 | `MAX_REPAIR_DEPTH` |
| Tours d’agent | 12 par appel | `AGENT_MAX_TURNS` |
| Tokens LLM par épisode | 2 M | compteur dans `cost_ledger` |

### Observabilité

- **Traces** OpenTelemetry de l’API au worker ; attributs `universe_id`, `episode_id`, `unit_id`, `take_id` sur chaque span.
- **Langfuse** pour chaque appel LLM (prompt, outils, tokens, coût), relié à la trace.
- **Temporal UI** pour l’état des workflows ; chaque workflow a un ID lisible (`episode-build-<episode_id>`).
- **Sentry** pour les erreurs API, worker et web.
- **Tableau de bord interne** (page `/costs` + requêtes SQL) : coût par épisode, taux d’acceptation au premier passage, minutes de revue, défauts par code.

### Stratégie de tests

| Niveau | Outils | Ce qui est couvert | Quand |
| --- | --- | --- | --- |
| Unitaire | pytest, hypothesis | Réducteurs du ledger, passes du compilateur, planificateur, `cache_key`, templates de prompt (snapshots) | Chaque commit |
| Contrat fournisseur | vcrpy (cassettes), snapshots JSON | `build_*` produit exactement la requête attendue ; parsing des réponses et erreurs | Chaque commit |
| Intégration | testcontainers (Postgres+pgvector, MinIO) | Repositories, migrations, change sets concurrents, BudgetGuard sous concurrence | Chaque PR |
| Workflow | Environnement de test Temporal (temps accéléré) | Portes, signaux, retries, budget dépassé, annulation | Chaque PR |
| Agents | `FakeLLM` (réponses scriptées) + 10 cas d’évaluation réels lancés à la main | Boucle outils, validation, retries ; qualité du script en éval séparée | PR / hebdomadaire |
| Épisode doré | `scripts/run_golden_episode.py` avec fakes | De l’intention à l’export : tous les statuts, fichiers produits, événements fusionnés | Chaque PR |
| Web | Vitest, Playwright | Composants, file de revue au clavier, flux d’approbation | Chaque PR |
| Smoke réel | `scripts/smoke_*.py` | Un appel réel par fournisseur, coût < 2 $ | À la main |

L’épisode doré est le test le plus important : s’il passe, le système fonctionne de bout en bout sans dépenser un centime.

## 20. Plan d’exécution : jalons et tickets

Le développement suit dix jalons, M0 à M9, ordonnés par dépendances. Chaque ticket fait de quelques heures à deux jours de travail pour un agent de code supervisé ; les durées indiquées sont des estimations pour un fondateur seul assisté d’un agent. Ordre d’exécution : M0 → M1 → M2 → M3 → M4 → M5 → M8 → M6 → M7 → M9. M8 passe avant M6 pour obtenir un épisode complet de bout en bout dès la semaine 10, puis la QC automatique réduit le temps de revue.

*Diagram: Dix jalons et quatre portes : on ne passe à la suite qu’avec un résultat mesuré (graphe des jalons · 10 jalons, 4 portes de phase)*

M2 et M3 ne dépendent que de M1 et peuvent avancer en parallèle si deux agents travaillent ; tout le reste est séquentiel.

### M0 — Fondations (semaine 1)

| ID | Tâche | Critères d’acceptation |
| --- | --- | --- |
| M0-00 | Spike manuel : produire un épisode de 45 s avec des scripts jetables qui appellent Muse Image 2 et Muse Video 2 ; noter chaque échec dans `docs/spike.md` | Vérification manuelle : un MP4 publié, liste des échecs classée par fréquence |
| M0-01 | Monorepo : workspaces uv et pnpm, ruff, mypy, ESLint, Prettier, pre-commit, GitHub Actions | `uv run pytest` et `pnpm lint` passent en CI sur le squelette |
| M0-02 | `infra/docker-compose.yml` : Postgres 16 + pgvector, MinIO, Temporal dev, Langfuse ; `scripts/check_env.py` | Tous les services sains ; le script affiche OK pour chacun |
| M0-03 | `settings.py` (pydantic-settings), structlog JSON, `errors.py` | Variable manquante = erreur explicite au démarrage ; logs JSON avec champs liés |
| M0-04 | SQLAlchemy 2 async, session, Alembic ; première migration = DDL de la section 7 | `upgrade` puis `downgrade` puis `upgrade` passent sur testcontainers |
| M0-05 | FastAPI : `/health`, erreurs RFC 9457, export OpenAPI, génération du client TS | `/health` rapporte base, stockage, Temporal ; `pnpm gen:api` produit le client |
| M0-06 | Next.js : Auth.js avec liste blanche, mise en page (navigation, panneau de chat vide) | Playwright : connexion OK, e-mail hors liste refusé |

### M1 — Canon (semaines 2 et 3)

| ID | Tâche | Critères d’acceptation |
| --- | --- | --- |
| M1-01 | Modèles IR (section 9) et `scripts/export_schemas.py` | JSON Schema et types TS générés ; champ inconnu rejeté ; aller-retour JSON sans perte |
| M1-02 | Modèles d’événements (section 8) et `EventStore.append/read` avec branches | Lecture sur `ep-<n>` = `main` jusqu’à `base_seq` + branche ; écriture transactionnelle |
| M1-03 | Réducteurs et projections (`EntityState`, `PropLocations`, `KnowledgeView`, `RelationshipGraph`, `OpenThreads`) + instantanés | Test par propriétés : instantané + suite = rejeu complet ; rejeu déterministe |
| M1-04 | Cycle de vie des change sets | Deux applications concurrentes sur le même sujet : une `applied`, une `conflicted` ; attribut du noyau = `awaiting_approval` |
| M1-05 | Lint du canon : exécuteurs `structured` et `llm` (FakeLLM en test) | Sur l’univers de démo, « Gus grimpe » et « sécheuse 7 » sont signalés |
| M1-06 | Fusion de branche à la publication | Conflit détecté sur même sujet et attribut ; `EpisodePublished` émis sinon |
| M1-07 | Routes API univers, entités, événements, change sets, règles | Tests d’intégration sur chaque route |
| M1-08 | `scripts/seed_demo_universe.py` : Mira, Gus, laverie, chaussette rouge, règles | Requêtes d’état renvoient les valeurs attendues (bandage gauche depuis ép. 12) |

### M2 — Assets et capsules (semaine 4)

| ID | Tâche | Critères d’acceptation |
| --- | --- | --- |
| M2-01 | Stockage adressé par contenu : upload présigné, finalisation avec vérification SHA-256, déduplication | Même fichier envoyé deux fois = un seul asset |
| M2-02 | Sonde média (ffprobe), vignettes | Dimensions, durée et fps enregistrées ; vignette créée |
| M2-03 | Items de capsule : ajout, approbation, ancre, retrait | API et tests ; une ancre ne peut être retirée que par un humain |
| M2-04 | Service d’embedding DINOv2 sur Modal + index pgvector + `nearest_views` par angle | Embedder factice en test ; `scripts/smoke_embed.py` sur GPU réel |
| M2-05 | Pages de canon : golden record, grille de capsule, historique, curseur de temps d’histoire | Playwright : l’état de Mira change entre l’ép. 11 et l’ép. 12 |

### M3 — Fournisseurs (semaines 5 et 6)

| ID | Tâche | Critères d’acceptation |
| --- | --- | --- |
| M3-01 | `providers/base.py`, chargement de `capabilities.yaml`, normalisation des erreurs | Clé inconnue dans le YAML = erreur au démarrage |
| M3-02 | `BudgetGuard` + `cost_ledger` | 20 réservations concurrentes ne dépassent jamais le budget ; `BudgetExceeded` non retentable |
| M3-03 | `FakeVideoBackend`, `FakeImageBackend`, `FakeLLM` | Échecs, latence et coût configurables |
| M3-04 | `MetaMuseVideoBackend` : `build_generate/edit/continue`, `submit`, `poll`, `download`, normalisation vidéo | Snapshots des corps de requête ; cassettes pour statuts et erreurs ; balise sans média refusée avant envoi |
| M3-05 | `FalMuseVideoBackend` | La même suite de tests de contrat passe, paramétrée sur les deux back ends |
| M3-06 | `MetaMuseImageBackend` (+ fal) | Tests de contrat ; tailles multiples de 16 respectées |
| M3-07 | Voix temporaires ElevenLabs | Cassette ; fichier WAV stocké comme asset |
| M3-08 | Scripts smoke réels (`smoke_muse_video.py`, `smoke_muse_image.py`) | Vérification manuelle, coût < 2 $ |

### M4 — Compilateur (semaines 6 et 7)

| ID | Tâche | Critères d’acceptation |
| --- | --- | --- |
| M4-01 | `lower_story` via l’agent cinématographe (FakeLLM en test) | Somme des durées = cible ± 2 s ; chaque réplique dans un plan |
| M4-02 | `derive_contracts` | Le bandage gauche de Mira devient un prédicat sur chaque plan où elle apparaît |
| M4-03 | `group_units` | Tests par propriétés : aucune unité > durée max ; ordre et couverture des plans conservés |
| M4-04 | `plan_references` (rules-1) | Contraintes dures respectées ; taille ≤ limite ; résultat déterministe |
| M4-05 | Dialecte Muse (Jinja2) et numérotation des balises | Snapshots ; chaque `@ImageN` a son média |
| M4-06 | `cache_key`, `artifacts`, `artifact_edges`, `invalidate` | Modifier une réplique invalide seulement son unité et ses descendants |

### M5 — Orchestration et agents (semaines 7 et 8)

| ID | Tâche | Critères d’acceptation |
| --- | --- | --- |
| M5-01 | Worker Temporal, enveloppes d’activités (heartbeats, politiques de retry) | L’environnement de test Temporal exécute un workflow vide |
| M5-02 | `GenerateUnitWorkflow` (section 12) avec les états de prise (section 13) | Avec fakes : retry si `retryable`, arrêt sur `content_policy`, sortie copiée dans le stockage |
| M5-03 | `EpisodeBuildWorkflow` avec signaux de portes et requêtes de statut | Test : portes signalées dans l’ordre ; annulation propre ; reprise après redémarrage du worker |
| M5-04 | Boucle d’agent showrunner : outils, validation, 3 retries, Langfuse | Conversation scriptée (FakeLLM) produit une `StoryIR` valide et un change set |
| M5-05 | Constructeur de context pack | Budget de tokens respecté ; priorités tronquées dans l’ordre |
| M5-06 | `POST /chat` en SSE + panneau de chat avec cartes `StoryIR` et diff de change set | Playwright : approuver un change set depuis le chat |
| M5-07 | Animatique : plaques ou keyframes, voix temporaires, diaporama FFmpeg | MP4 d’animatique produit avec les fakes |
| M5-08 | Page épisode : bande de plans, barre de portes, progression en direct | Playwright : intention → script approuvé → animatique approuvée → génération lancée |

### M6 — QC et réparation (semaines 11 à 13)

| ID | Tâche | Critères d’acceptation |
| --- | --- | --- |
| M6-01 | Échantillonnage, détection de coupes, alignement sur les plans | Clip de test à 3 coupes correctement aligné |
| M6-02 | Score d’identité (Modal), assignation hongroise, courbe de dérive | Clip de test avec personnages inversés = `ID_SWAP` |
| M6-03 | Juge VLM des prédicats (JSON strict) | FakeLLM en CI ; jeu de 20 images labellisées évalué à la main |
| M6-04 | ASR WhisperX, comparaison au script, attribution des locuteurs | WAV de test avec réplique fausse = `DIALOGUE_MISMATCH` |
| M6-05 | Agrégation des défauts et `take_confidence` (heuristique initiale) | Lignes `qc_checks` et `defects` écrites ; confiance entre 0 et 1 |
| M6-06 | Opérateurs de réparation (edit, trim\_continue, redub, regenerate\_shot, regenerate\_unit) | Chaque opérateur crée une prise enfant liée à sa source |
| M6-07 | Planificateur de réparation intégré à `GenerateUnitWorkflow` | Test : défaut → édition → QC OK ; profondeur max respectée puis escalade en revue |
| M6-08 | `SeedanceBackend` (second back end) | Suite de contrat paramétrée passe |

### M7 — Revue et console (semaines 13 et 14)

| ID | Tâche | Critères d’acceptation |
| --- | --- | --- |
| M7-01 | API et page de file de revue, raccourcis clavier, chips de raison | Playwright : 10 items traités au clavier seul |
| M7-02 | Notes datées sur l’image → défaut manuel → réparation | Une note crée un défaut et lance la réparation |
| M7-03 | Page de plan : prises côte à côte, courbe de dérive, piste de défauts, tiroir de lignage | Requête exacte et références visibles pour chaque prise |
| M7-04 | Carte de l’histoire et page des change sets | Fils ouverts affichés ; approbation d’un diff |
| M7-05 | Page des coûts | Totaux identiques à `cost_ledger` |

### M8 — Post-production, export et déploiement (semaines 9 et 10, juste après M5)

| ID | Tâche | Critères d’acceptation |
| --- | --- | --- |
| M8-01 | Timeline OTIO depuis les prises approuvées | Fichier `.otio` valide, rechargeable |
| M8-02 | Assemblage FFmpeg, mixage des re-doublages, loudness | Durée finale = somme des plans ± 1 image ; −14 LUFS ± 1 |
| M8-03 | Sous-titres ASS et SRT depuis le script, alignés | Chaque réplique affichée pendant sa diction ± 150 ms |
| M8-04 | Upscale, profils d’export, variantes d’accroche | Trois fichiers 1080×1920 + proxy de revue |
| M8-05 | Porte finale → fusion de branche → enrichissement des capsules avec garde de dérive | Événements dans `main` ; images sous le seuil exclues |
| M8-06 | `scripts/run_golden_episode.py` en CI | L’épisode doré passe sans réseau payant |
| M8-07 | Déploiement : images Docker, Fly.io, Vercel, Temporal Cloud, Modal, Sentry | Vérification manuelle : un épisode réel produit en production |

### M9 — Échelle (phase 3, semaines 15 à 24)

| ID | Tâche | Critères d’acceptation |
| --- | --- | --- |
| M9-01 | Éditeur de Stage (R3F) : marques, caméras, proxies de personnages | Marques et caméras enregistrées et rechargées |
| M9-02 | Plaques de point de vue rendues et restylées en keyframes | Plaque liée à `stage_camera_id` utilisée comme référence |
| M9-03 | Prédicats spatiaux (`at_mark`, `left_of`) vérifiés par la perception | `SPATIAL_MISMATCH` détecté sur clip de test |
| M9-04 | Tête d’identité apprise (perte triplet), réentraînement hebdomadaire | Meilleure séparation que le centroïde sur le jeu de validation |
| M9-05 | Calibration isotone de `take_confidence` + audit aléatoire 10 % | Erreur de calibration mesurée et affichée |
| M9-06 | Planificateur de références appris (Thompson sampling) | Taux d’acceptation au premier passage ≥ rules-1 sur 50 unités en A/B |
| M9-07 | Routeur et `model_evals` avec évaluations canari nocturnes | Un nouveau modèle ajouté au YAML est évalué sans code |

## 21. Fichier CLAUDE.md pour l’agent de code

Copie ce bloc à la racine du dépôt avant le premier ticket. Il résume les règles que l’agent doit relire à chaque session.

```markdown
# AI Animation Studio — instructions for coding agents

## What this is
An AI-native animation studio. Canon is an event-sourced ledger; episodes are compiled
from canon into generation requests; generators are swappable back ends; QC checks every take.
Full spec: docs/plan.md. Read sections 2, 3, 9 before changing domain code.

## Commands
- Setup: `uv sync && pnpm install && docker compose -f infra/docker-compose.yml up -d`
- Migrate: `uv run alembic upgrade head`
- API: `uv run uvicorn services.api.main:app --reload`
- Worker: `uv run python -m services.worker.main`
- Web: `pnpm --filter web dev`
- Tests: `uv run pytest -q` ; `pnpm --filter web test` ; `uv run python scripts/run_golden_episode.py`
- Types: `uv run python scripts/export_schemas.py` after any change in studio_core/ir
- Lint: `uv run ruff check . && uv run mypy packages/core` ; `pnpm lint`

## Hard rules
1. Never call a paid provider in tests. Use Fake* backends, FakeLLM and cassettes.
2. Every paid call goes through BudgetGuard. No direct adapter calls from workflows.
3. Nothing writes canon except ChangeSet.apply(). Agents only propose.
4. IR models are frozen, extra="forbid". Schema change = ADR + migration + regenerated TS types, same PR.
5. Temporal workflow code is deterministic: no I/O, no datetime.now(), no random, no LLM calls.
   All of that lives in activities.
6. Copy every provider output to our object store immediately (Meta deletes after 30 days).
7. Store the exact provider request (takes.request) and its sha256 before submitting.
8. Thresholds, budgets, model names: config files or settings, never literals in code.
9. One ticket per branch and PR; commit messages start with the ticket ID.
10. If something is ambiguous, pick the simplest option consistent with docs/plan.md,
    write one line in docs/decisions.md, continue.

## Conventions
- Python 3.12, async everywhere in I/O code, type hints required, ruff + mypy strict in core.
- Identifiers in English. Human-readable IDs like ep14.sh04 alongside UUIDs.
- SQL via SQLAlchemy 2 typed models; no raw SQL outside ledger/projections.py and migrations.
- Errors: raise domain exceptions from studio_core/errors.py; API maps them to RFC 9457.
- Logs: structlog with episode_id/unit_id/take_id bound when known.
- Frontend: server data via TanStack Query + generated client; no fetch() in components.

## Definition of done
- Acceptance criteria of the ticket covered by tests that pass in CI.
- Golden episode still passes.
- Docs updated if behaviour or contracts changed.
```

## 22. Décisions ouvertes

Ces points ne bloquent pas le démarrage : l’agent applique le choix par défaut et le fondateur tranche avant le jalon indiqué.

| Décision | Choix par défaut | À trancher avant |
| --- | --- | --- |
| Accès génération : Meta Model API ou fal | fal si la clé Meta n’est pas disponible ; l’adaptateur Meta reste le principal | M3 |
| Prix réel de Muse Video 2 hors promotion | Budgéter 0,16 $/s | M3 |
| Hébergement base : Neon ou Supabase | Neon | M0 |
| API et workers : Fly.io ou Render | Fly.io | M8 |
| Temporal Cloud ou auto-hébergé | Serveur de dev en local, Temporal Cloud en prod | M8 |
| Direction artistique et design « générable » de la première série | Univers de démonstration « Moon Laundromat » | M2 (décision créative du fondateur) |
| Voix : audio natif Muse ou re-doublage ElevenLabs | Audio natif, re-doublage en réparation | M6 |
| Langue des épisodes | Anglais, sous-titres FR en option | M8 |
| Upscaler 720p → 1080p | À évaluer sur 5 plans de référence | M8 |
| Conditions commerciales et droits sur les sorties de chaque fournisseur | Lecture des conditions + avis juridique | Avant la première monétisation |

## Sources

Détails fournisseurs vérifiés le 18 décembre 2026 ; ils changent vite.

- [Muse Video 2 API reference (Meta)](https://dev.meta.ai/docs/muse-video)
- [Build with Muse Image 2 and Muse Video 2 (Meta developer blog)](https://dev.meta.ai/resources/blog/build-with-muse-image-2-and-muse-video-2)
- [Muse Image 2 and Muse Video 2 on fal : endpoints et limites](https://fal.ai/learn/devs/muse-image-2-and-muse-video-2)
- [Muse Video 2 reference-to-video : schéma et prix (fal)](https://fal.ai/models/meta/muse-video-2/reference-to-video/llms.txt)
- [Lancement de Muse Image 2 et Muse Video 2 (TestingCatalog)](https://www.testingcatalog.com/meta-releases-muse-image-2-and-muse-video-2-on-muse-and-apis/)
- [Seedance 2.5 quickstart (Together AI)](https://docs.together.ai/docs/seedance2.5-quickstart)
- [AI animation studio: system design (document de conception)](https://claude.ai/artifact/LPgQ8iANJGsB59GdNdrn3M)
