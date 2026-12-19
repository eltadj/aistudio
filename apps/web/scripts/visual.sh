#!/usr/bin/env bash
# Runs the visual suite in the Playwright Docker image, as CI does (docs/plan.md 19).
#   scripts/visual.sh                          compare with the references
#   scripts/visual.sh --update-snapshots=changed   rewrite the references that changed
set -euo pipefail

IMAGE="mcr.microsoft.com/playwright:v$(node -p "require('@playwright/test/package.json').version")-noble"
REPO="$(git rev-parse --show-toplevel)"

# Same path inside and outside: pnpm's node_modules links stay valid.
exec docker run --rm --init --ipc=host \
  -v "$REPO:$REPO" -w "$REPO/apps/web" \
  -e CI -e NEXT_TELEMETRY_DISABLED=1 \
  "$IMAGE" \
  node_modules/.bin/playwright test -c playwright.visual.config.ts "$@"
