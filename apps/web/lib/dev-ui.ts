/** The component gallery (/dev/ui) exists everywhere except production (STUDIO_ENV=prod). */
export function devUiEnabled(env: Record<string, string | undefined> = process.env): boolean {
  return (env.STUDIO_ENV ?? "dev").trim().toLowerCase() !== "prod";
}
