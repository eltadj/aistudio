/** E-mail allowlist (MVP: a single creator). Shared by Auth.js callbacks and page guards. */

export function parseAllowlist(raw: string | undefined): string[] {
  return (raw ?? "")
    .split(",")
    .map((e) => e.trim().toLowerCase())
    .filter(Boolean);
}

export function isAllowed(email: string | null | undefined, allowlist: string[]): boolean {
  if (!email) return false;
  return allowlist.includes(email.trim().toLowerCase());
}

export function serverAllowlist(): string[] {
  return parseAllowlist(process.env.ALLOWED_EMAILS);
}
