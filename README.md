# AI Animation Studio

Studio d'animation natif IA : un créateur seul produit des séries animées courtes (30–60 s, 9:16)
dont les personnages, les lieux et l'histoire restent cohérents sur des centaines d'épisodes.

Une série est traitée comme du code : le canon est un journal d'événements versionné (World Ledger),
chaque épisode est une compilation de ce canon vers des requêtes de génération, les générateurs
sont des back ends interchangeables, et la continuité est une suite de tests exécutée sur chaque prise.

- Spécification d'implémentation : [`docs/plan.md`](docs/plan.md)
- Conventions pour les agents de code : [`CLAUDE.md`](CLAUDE.md)
- Décisions prises pendant le code : [`docs/decisions.md`](docs/decisions.md), ADR dans [`docs/adr/`](docs/adr/)

## Déploiement Vercel (optionnel)

Voir [`docs/deployment-vercel.md`](docs/deployment-vercel.md) pour le projet Services,
la liaison privée Web → API et le worker Temporal.

## Démarrage local

Prérequis : Python 3.12+, [uv](https://docs.astral.sh/uv/), Node 22+, pnpm 10, Docker, FFmpeg.

```bash
uv sync
pnpm install
cp .env.example .env
docker compose -f infra/docker-compose.yml up -d
uv run python scripts/check_env.py
uv run alembic upgrade head
uv run python scripts/seed_demo_universe.py   # univers de démo « Moon Laundromat »
```

Puis, dans trois terminaux :

```bash
uv run uvicorn services.api.main:app --reload
```

```bash
uv run python -m services.worker.main
```

```bash
pnpm --filter web dev
```

## Tests

```bash
uv run pytest -q
```

```bash
pnpm lint && pnpm typecheck && pnpm test
```

Aucun test n'appelle un fournisseur payant : fakes et cassettes partout (principe P8).

## Structure

| Dossier | Contenu |
| --- | --- |
| `packages/core/studio_core` | Toute la logique métier : IR, ledger, assets, compilateur, fournisseurs |
| `services/api` | API FastAPI (adaptateur fin) |
| `services/worker` | Worker Temporal (adaptateur fin) |
| `apps/web` | Console Next.js |
| `packages/ts-types` | Types TypeScript générés (IR et API), ne pas éditer |
| `migrations` | Migrations Alembic |
| `config` | Registre de capacités, seuils, budgets, raisons de revue |
| `infra` | docker-compose local, Dockerfiles, apps Modal |
| `scripts` | Export des schémas, données de démo, épisode doré, smoke tests |
