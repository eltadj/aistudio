# Petites décisions prises pendant le code

Une ligne par décision, la plus récente en bas. Les décisions qui changent un contrat (IR, DDL,
interface fournisseur) vont dans `docs/adr/`.

- 2026-12-18 · M0 · Politique de branches : la session de développement impose une seule branche (`claude/sweet-brown-gdlu15`) ; chaque ticket y est un commit distinct préfixé par son identifiant, au lieu d'une branche et d'une PR par ticket.
- 2026-12-18 · M0-00 · Le spike manuel (appels réels Muse Image 2 / Muse Video 2) n'est pas fait par l'agent : il exige des clés payantes et une vérification humaine. À faire par le fondateur ; `docs/spike.md` reste à écrire.
- 2026-12-18 · M0-01 · Workspace uv : le projet racine `aistudio` (non empaqueté) porte `services/` et `scripts/` ; `packages/core` (`studio-core`) est le seul membre bibliothèque. `services.api.main:app` s'importe depuis la racine, comme dans les commandes de `CLAUDE.md`.
- 2026-12-18 · M0-01 · ESLint 9 au lieu de 10 (les plugins de `eslint-config-next` ne déclarent pas encore ESLint 10) ; TypeScript 6.0 (`eslint-config-next` exige < 6.1).
- 2026-12-18 · M0-01 · `ruff format` exclut les fichiers Markdown (il reformaterait les blocs de code du plan).
- 2026-12-18 · M0-02 · L'image officielle `minio/minio` n'est plus publiée sur Docker Hub : `infra/docker-compose.yml` utilise `pgsty/minio` (build communautaire du même serveur, inclut `mc`). Remplaçable par `quay.io/minio/minio` si disponible.
- 2026-12-18 · M0-02 · Langfuse v3 (ClickHouse + Redis en plus) est dans le profil compose `observability` pour garder la pile par défaut légère ; `check_env.py` ne le vérifie que si `LANGFUSE_HOST` est défini.
- 2026-12-18 · M0-02 · `studio_core.health` regroupe les sondes (base, stockage, Temporal, Langfuse, FFmpeg) partagées par `check_env.py` et `/health` ; `temporalio` devient une dépendance de `studio-core`.
- 2026-12-18 · M0-05 · L'API vérifie un JWT HS256 court (5 min, audience `studio-api`, e-mail sur liste blanche) frappé côté serveur par la console avec `API_JWT_SECRET` ; `/health` reste public et répond 503 si une dépendance est en panne.
- 2026-12-18 · M0-06 · Auth.js v5 (bêta, seule version compatible Next 16) : Google en production ; `AUTH_DEV_LOGIN=true` ajoute une connexion par e-mail seul pour le développement et Playwright, refusée si `STUDIO_ENV=prod`. La liste blanche est vérifiée au `signIn` et à chaque rendu du layout de la console (pas de `proxy.ts`).
- 2026-12-18 · M0-06 · `@playwright/test` figé en 1.63.0, la version des navigateurs préinstallés dans le conteneur de développement ; la CI installe le Chromium correspondant.
- 2026-12-18 · M0-06 · shadcn/ui sera ajouté avec les premiers composants riches (M2-05) ; le squelette n'utilise que Tailwind.
- 2026-12-18 · M1-01 · `StoryTime` borne ses champs (épisode 0–32 767, autres niveaux 0–65 535) pour que `story_pos` ne déborde jamais ; `story_pos()`, `split_story_pos()` et `end_of_episode()` vivent dans `studio_core.ir.base` (module sans dépendance) et sont réutilisés par le ledger.
- 2026-12-18 · M1-01 · Les champs `dict` sans paramètres du plan sont typés `dict[str, Any]` (mypy strict) ; le JSON Schema est inchangé.
- 2026-12-18 · M1-02 · Un op de change set est `{subject_id?, story_pos | at, event: {type, …}, source_ref?}` ; le sujet est déduit du payload quand il est implicite (accessoire, personnage, côté `a` d'une relation). `EntityCreated` porte aussi `description_short` (colonne de `entities`) et crée la ligne `entities` ; son `subject_id` est fourni par le proposant pour que les ops suivants puissent le référencer.
- 2026-12-18 · M1-02 · Les références d'accessoire (`from_ref`, `to_ref`) sont des identifiants d'entité (personnage ou lieu) ou `null`. `EpisodePublished` ajoute un champ optionnel `branch`. Un `Retcon` sur `main` renseigne `superseded_by` ; sur une branche d'épisode, les projections l'appliquent dynamiquement.
- 2026-12-18 · M1-03 · Les relations sont orientées (`a|b|kind`) ; les instantanés ne sont écrits que sur `main` (une branche les réutilise si `last_seq ≤ base_seq`) ; un instantané est ignoré dès qu'un événement du sujet arrive après lui avec un `story_pos` antérieur, ou qu'un `Retcon` postérieur existe ; `last_seq` d'un instantané = plus grand `seq` replié.
