import { defineConfig, devices } from "@playwright/test";

/**
 * The production rehearsal (ST-05): the console compiled (`next build`), console and API in
 * `STUDIO_ENV=prod`, API and worker in two processes, the real provider adapters on recorded
 * answers (scripts/e2e_prod.py). Starts from an empty studio.
 */
const PORT = Number(process.env.E2E_PROD_PORT ?? 3223);
const API_PORT = Number(process.env.E2E_PROD_API_PORT ?? 8223);
export const CREATOR = "creator@example.com";
export const AUTH_SECRET = "e2e-auth-secret-not-for-production-0123456789";

export default defineConfig({
  testDir: "e2e/production",
  timeout: 300_000,
  workers: 1,
  forbidOnly: Boolean(process.env.CI),
  retries: 0,
  reporter: process.env.CI ? "github" : "list",
  use: {
    baseURL: `http://localhost:${PORT}`,
    trace: "off",
    actionTimeout: 20_000,
    reducedMotion: "reduce",
    locale: "fr-FR",
    timezoneId: "UTC",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    {
      command: `uv run python scripts/e2e_prod.py --port ${API_PORT}`,
      cwd: "../..",
      url: `http://127.0.0.1:${API_PORT}/api/v1/health`,
      reuseExistingServer: !process.env.CI,
      timeout: 180_000,
      gracefulShutdown: { signal: "SIGTERM", timeout: 15_000 },
    },
    {
      command: `pnpm exec next build && pnpm exec next start --port ${PORT}`,
      url: `http://localhost:${PORT}/login`,
      reuseExistingServer: !process.env.CI,
      timeout: 300_000,
      env: {
        NEXT_DIST_DIR: ".next-prod",
        STUDIO_ENV: "prod",
        AUTH_SECRET,
        AUTH_URL: `http://localhost:${PORT}`,
        AUTH_TRUST_HOST: "true",
        // Refused in production: the login page must not offer it.
        AUTH_DEV_LOGIN: "true",
        AUTH_GOOGLE_ID: "recorded",
        AUTH_GOOGLE_SECRET: "recorded",
        ALLOWED_EMAILS: CREATOR,
        API_URL: `http://127.0.0.1:${API_PORT}`,
        API_JWT_SECRET: "e2e-api-jwt-secret-not-for-production-0123456789",
        NEXT_TELEMETRY_DISABLED: "1",
      },
    },
  ],
});
