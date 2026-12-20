/**
 * Same-origin proxy to the studio API (`/api/v1/*` → `${API_URL}/api/v1/*`).
 *
 * The browser never holds an API token: this handler checks the Auth.js session and the
 * allowlist, then mints a short-lived JWT server-side (lib/api-token.ts). Redirects are
 * passed through, so `<img src="/api/v1/assets/{id}/content">` lands on a presigned URL.
 */
import type { NextRequest } from "next/server";
import { auth } from "@/auth";
import { isAllowed, serverAllowlist } from "@/lib/allowlist";
import { mintApiToken } from "@/lib/api-token";

// On Vercel a function stops at its limit: live updates (SSE) and Claude's answers stream
// through here, and an EventSource reconnects by itself when its request ends.
export const maxDuration = 300;
export const dynamic = "force-dynamic";

const REQUEST_HEADERS = ["accept", "content-type", "idempotency-key"];
const RESPONSE_HEADERS = ["cache-control", "content-type", "idempotency-replayed", "location"];

function problem(status: number, title: string, detail: string): Response {
  return Response.json(
    { type: "about:blank", title, status, detail },
    { status, headers: { "content-type": "application/problem+json" } },
  );
}

async function proxy(
  request: NextRequest,
  { params }: { params: Promise<{ path: string[] }> },
): Promise<Response> {
  const session = await auth();
  const email = session?.user?.email;
  if (!email || !isAllowed(email, serverAllowlist())) {
    return problem(401, "Authentication required", "sign in to the console first");
  }
  const { path } = await params;
  const base = process.env.API_URL ?? "http://localhost:8000";
  const target = new URL(`/api/v1/${path.map(encodeURIComponent).join("/")}`, base);
  target.search = request.nextUrl.search;

  const headers = new Headers({ authorization: `Bearer ${await mintApiToken(email)}` });
  for (const name of REQUEST_HEADERS) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }
  const hasBody = !["GET", "HEAD"].includes(request.method);
  let upstream: Response;
  try {
    upstream = await fetch(target, {
      method: request.method,
      headers,
      body: hasBody ? await request.arrayBuffer() : undefined,
      redirect: "manual",
      cache: "no-store",
      // A closed EventSource (or a cancelled request) closes the upstream request too.
      signal: request.signal,
    });
  } catch {
    return problem(502, "API unreachable", `the studio API at ${base} did not answer`);
  }
  const out = new Headers();
  for (const name of RESPONSE_HEADERS) {
    const value = upstream.headers.get(name);
    if (value) out.set(name, value);
  }
  return new Response(upstream.body, { status: upstream.status, headers: out });
}

export { proxy as DELETE, proxy as GET, proxy as PATCH, proxy as POST, proxy as PUT };
