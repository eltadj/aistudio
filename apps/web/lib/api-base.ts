/**
 * Resolve the studio API at request time, on the server. Vercel injects the
 * deployment-specific binding; the manual API_URL and localhost are for
 * non-Vercel development/hosting. Never expose the binding to the browser.
 */
export function studioApiBaseUrl(
  env: Readonly<Record<string, string | undefined>> = process.env,
): string {
  const configured =
    env.STUDIO_API_INTERNAL_URL?.trim() || env.API_URL?.trim() || env.NEXT_PUBLIC_API_URL?.trim();
  if (configured) return configured;
  if (env.VERCEL === "1" || env.STUDIO_ENV === "prod") {
    throw new Error("Studio API binding or server URL is missing");
  }
  return "http://localhost:8000";
}
