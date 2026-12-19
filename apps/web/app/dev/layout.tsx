import { notFound } from "next/navigation";
import { connection } from "next/server";
import type { ReactNode } from "react";
import { devUiEnabled } from "@/lib/dev-ui";

/** Developer pages: decided per request (never prerendered), 404 when STUDIO_ENV=prod. */
export default async function DevLayout({ children }: { children: ReactNode }) {
  await connection();
  if (!devUiEnabled()) notFound();
  return children;
}
