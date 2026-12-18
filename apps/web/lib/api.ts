/** Typed API client generated from the OpenAPI document (`pnpm gen:api`). */
import createClient from "openapi-fetch";
import type { paths } from "@studio/ts-types/api";

export function apiClient(token?: string) {
  const client = createClient<paths>({
    baseUrl: process.env.API_URL ?? process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000",
  });
  if (token) {
    client.use({
      onRequest({ request }) {
        request.headers.set("Authorization", `Bearer ${token}`);
        return request;
      },
    });
  }
  return client;
}
