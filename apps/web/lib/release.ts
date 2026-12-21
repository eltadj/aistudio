/**
 * Console and API at the same commit (ST-04). The deploy workflow sets the commit on both:
 * `NEXT_PUBLIC_STUDIO_RELEASE` at the console's build, `STUDIO_RELEASE` on the API, which
 * `GET /api/v1/version` returns. Outside a deploy (local, tests) either may be missing.
 */
export const CONSOLE_RELEASE: string | null = process.env.NEXT_PUBLIC_STUDIO_RELEASE || null;

/** True only when both sides know their commit and they differ. */
export function releaseMismatch(
  consoleRelease: string | null | undefined,
  apiRelease: string | null | undefined,
): boolean {
  return Boolean(consoleRelease && apiRelease && consoleRelease !== apiRelease);
}

export function shortRelease(release: string): string {
  return release.slice(0, 7);
}
