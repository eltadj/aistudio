# Vercel Services deployment

This is an optional deployment target in addition to the local Docker Compose setup.
Vercel Services and Daemons are public beta. No paid provider is called during a build.

## Services and routing

| Name     | Runtime / root                            | Public ingress                                               |
| -------- | ----------------------------------------- | ------------------------------------------------------------ |
| `web`    | Next.js, `apps/web`                       | All paths, including Auth.js and the authenticated API proxy |
| `api`    | FastAPI in the root Dockerfile            | None; private service binding from `web`                     |
| `worker` | Temporal daemon using the same Dockerfile | None; polls Temporal, does not receive HTTP                  |

`packages/core` is a Python workspace dependency, not an HTTP service.
The web service reads `STUDIO_API_INTERNAL_URL` at request time. Vercel injects
this variable; do not create or assign it yourself. Browser requests continue to
use same-origin `/api/v1/*`, where Next.js authenticates the session and sends a
short-lived JWT to FastAPI. `/api/auth/*` remains with Auth.js. For independent
hosting/local development the web server can use `API_URL`.

## Import and runtime environment

Import the repository root (`./`) with the Services preset. Do not separately
import `packages/core`. Keep the pnpm workspace available to the web build.
Set the production environment variables using the names in `.env.example`.
Never place keys in public variables or commit them.

- All deployed components: `STUDIO_ENV=prod` and `ALLOWED_EMAILS` (your allowlist).
- Web and API: use the same strong `API_JWT_SECRET` (32+ random bytes).
- Web: `AUTH_SECRET`, `AUTH_GOOGLE_ID`, `AUTH_GOOGLE_SECRET`, `AUTH_DEV_LOGIN=false`.
  Register `https://<your-domain>/api/auth/callback/google` in your Google OAuth client.
- API and worker: `DATABASE_URL` (PostgreSQL with pgvector), S3-compatible
  storage settings (`S3_ENDPOINT_URL`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`,
  `S3_BUCKET`, `S3_REGION`), and reachable Temporal settings
  (`TEMPORAL_ADDRESS`, `TEMPORAL_NAMESPACE`, `TEMPORAL_TASK_QUEUE`, and
  `TEMPORAL_API_KEY` for Temporal Cloud). Keep the API and worker on matching
  settings. Do not use the Docker Compose localhost defaults in the cloud.
- Provider keys as needed: `ANTHROPIC_API_KEY` for assistant calls;
  `META_MODEL_API_KEY` or `FAL_KEY`, `ELEVENLABS_API_KEY`, and Modal credentials
  for enabled generation and embedding providers. Use Vercel environment scopes
  to avoid sending credentials to environments that should not have access.
- Object storage must be accessible by the browser and the generation providers
  using presigned URLs. Configure its CORS rules for the console origin and
  the required PUT/GET/HEAD methods and headers.

Apply the database migrations once against the chosen database (including
pgvector), before starting either the API or worker:

```bash
uv sync --locked
uv run alembic upgrade head
```

The Vercel build does not run database migrations or call AI providers.
The database, object store and Temporal server are external dependencies.
Use separate preview and production databases and Temporal task queues where
possible: frontend/backend previews do not automatically start a Vercel daemon.

## Worker and quotas

The daemon is configured in the Paris region with zero instances by default.
This avoids provisioning a continuously running worker until the user is ready.
After the real service credentials are configured and the database is migrated,
the owner may scale it to one instance or run the worker on an external host
instead (using the same Temporal namespace/task queue and database).
Zero workers means new generation jobs can be queued but cannot complete.

Vercel Daemons run only in production on Hobby; they consume provisioned
memory quota even while idle. See the [Daemon docs](https://vercel.com/docs/daemons)
before enabling. Select a region close to the database and Temporal server.

## Local verification

The existing local startup instructions remain valid. To exercise the Vercel
service router and binding, install the current Vercel CLI, link the project,
and run `vercel dev` with Docker available. Supply development credentials and
external dependencies reachable from the API container (container localhost is
not the host machine). Run the Temporal worker separately for local generation
tests. Never point a local or preview worker at the production task queue.

```bash
docker build -t aistudio-vercel .
docker run --rm aistudio-vercel ffprobe -version
docker run --rm aistudio-vercel python -c "from services.api.main import app; from services.worker.main import build_worker; print(app.title)"
pnpm --filter web test
vercel dev
```

Validate sign-in, a session-protected API request, the gallery, presigned
uploads/downloads and the SSE reconnect behavior. Vercel Functions have finite
request durations: test the live jobs feed under the actual plan. Only then run
an explicitly approved, budget-capped real generation.

References: [Services](https://vercel.com/docs/services),
[bindings](https://vercel.com/docs/services/bindings),
[containers](https://vercel.com/docs/functions/runtimes/container), and
[Daemons](https://vercel.com/docs/daemons).
