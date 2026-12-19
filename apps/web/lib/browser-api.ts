/**
 * Typed client for Client Components. It calls the same-origin proxy (app/api/v1), which
 * adds the API token server-side: the browser never sees API_JWT_SECRET or a token.
 */
import createClient from "openapi-fetch";
import type { paths } from "@studio/ts-types/api";

export const browserApi = createClient<paths>({ baseUrl: "" });

/** `<img src>` of an asset: the API redirects to a presigned URL of the bytes. */
export function assetContentUrl(assetId: string): string {
  return `/api/v1/assets/${assetId}/content`;
}

/** Problem details (RFC 9457) turned into an Error that TanStack Query can hold. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly problem: unknown,
  ) {
    const detail =
      problem && typeof problem === "object" && "detail" in problem
        ? String((problem as { detail: unknown }).detail)
        : `HTTP ${status}`;
    super(detail);
  }
}

/** Unwrap an openapi-fetch result: the data, or an ApiError. */
export function unwrap<T>(result: { data?: T; error?: unknown; response: Response }): T {
  if (result.error !== undefined || result.data === undefined) {
    throw new ApiError(result.response.status, result.error);
  }
  return result.data;
}
