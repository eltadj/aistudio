import { defineConfig, devices } from "@playwright/test";

const PORT = Number(process.env.E2E_PORT ?? 3123);
const API_PORT = Number(process.env.E2E_API_PORT ?? 8123);
export const E2E_ALLOWED_EMAIL = "creator@example.com";
// Shared by Next (mints the token) and the API (verifies it). Test value only.
const API_JWT_SECRET = "e2e-api-jwt-secret-not-for-production-0123456789";

const STUDIO_WIDE = ["**/image-model.spec.ts", "**/video-model.spec.ts"];
// Captures run in the Playwright Docker image (playwright.visual.config.ts), the production
// rehearsal on the compiled console (playwright.prod.config.ts).
const ELSEWHERE = ["visual/**", "production/**"];

export default defineConfig({
  testDir: "e2e",
  timeout: 60_000,
  // The CI machine plays two browsers, the API, its worker and FFmpeg at the same time.
  expect: { timeout: process.env.CI ? 10_000 : 5_000 },
  fullyParallel: false,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? "github" : "list",
  testIgnore: ELSEWHERE,
  use: {
    baseURL: `http://localhost:${PORT}`,
    trace: "off",
    // A control that never becomes usable fails the test soon, with the reason.
    actionTimeout: 20_000,
    // Same frozen conditions as the captures: no motion, fixed locale and time zone.
    reducedMotion: "reduce",
    locale: "fr-FR",
    timezoneId: "UTC",
  },
  projects: [
    {
      name: "chromium",
      testIgnore: [...ELSEWHERE, ...STUDIO_WIDE],
      use: { ...devices["Desktop Chrome"] },
    },
    // What these change holds for the whole studio: alone, once the other specs are done.
    // Alone from the start: `playwright test --no-deps image-model video-model`.
    {
      name: "studio-wide",
      testMatch: STUDIO_WIDE,
      dependencies: ["chromium"],
      use: { ...devices["Desktop Chrome"] },
    },
  ],
  webServer: [
    {
      // Real API on a dedicated, freshly seeded database (scripts/e2e_api.py).
      command: `uv run python scripts/e2e_api.py --port ${API_PORT}`,
      cwd: "../..",
      url: `http://127.0.0.1:${API_PORT}/api/v1/openapi.json`,
      reuseExistingServer: !process.env.CI,
      timeout: 180_000,
      env: { API_JWT_SECRET, ALLOWED_EMAILS: E2E_ALLOWED_EMAIL },
    },
    {
      command: `pnpm exec next dev --port ${PORT}`,
      url: `http://localhost:${PORT}/login`,
      reuseExistingServer: !process.env.CI,
      timeout: 180_000,
      env: {
        AUTH_SECRET: "e2e-auth-secret-not-for-production-0123456789",
        AUTH_URL: `http://localhost:${PORT}`,
        AUTH_TRUST_HOST: "true",
        AUTH_DEV_LOGIN: "true",
        ALLOWED_EMAILS: E2E_ALLOWED_EMAIL,
        API_URL: `http://127.0.0.1:${API_PORT}`,
        API_JWT_SECRET,
        NEXT_TELEMETRY_DISABLED: "1",
      },
    },
  ],
});
