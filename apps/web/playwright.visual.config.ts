import { defineConfig, devices } from "@playwright/test";

/**
 * Visual regression (docs/plan.md 19): captures of /dev/ui against the references versioned
 * in e2e/__screenshots__. Always run inside the Playwright Docker image (same Chromium, same
 * system libraries), locally through scripts/visual.sh and in CI as the job's container:
 * text rendering differs between machines, the image does not.
 */
const PORT = Number(process.env.E2E_VISUAL_PORT ?? 3124);

export default defineConfig({
  testDir: "e2e/visual",
  snapshotPathTemplate: "e2e/__screenshots__/{testFilePath}/{arg}{ext}",
  timeout: 60_000,
  fullyParallel: false,
  forbidOnly: Boolean(process.env.CI),
  retries: 0,
  reporter: process.env.CI ? "github" : "list",
  expect: {
    // threshold 0.1 (per pixel, YIQ): low enough to see a border change on the dark theme
    // (line on panel differs by ~0.1); maxDiffPixelRatio absorbs anti-aliasing noise.
    toHaveScreenshot: {
      threshold: 0.1,
      maxDiffPixelRatio: 0.002,
      animations: "disabled",
      caret: "hide",
    },
  },
  use: {
    baseURL: `http://localhost:${PORT}`,
    trace: "off",
    reducedMotion: "reduce",
    locale: "fr-FR",
    timezoneId: "UTC",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: {
    // /dev/ui needs neither the API nor a login. Own build directory: a dev server of the
    // host can keep running on .next.
    command: `node_modules/.bin/next dev --port ${PORT}`,
    url: `http://localhost:${PORT}/dev/ui`,
    reuseExistingServer: false,
    timeout: 180_000,
    env: {
      NEXT_DIST_DIR: ".next-visual",
      AUTH_SECRET: "visual-auth-secret-not-for-production-0123456789",
      NEXT_TELEMETRY_DISABLED: "1",
    },
  },
});
