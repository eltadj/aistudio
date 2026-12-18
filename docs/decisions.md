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
