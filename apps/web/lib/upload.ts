/**
 * A file imported from the browser (docs/plan.md 7 and 16): hashed here, sent straight to the
 * object store with a presigned PUT, then checked and stored by the API. A file already stored
 * is not sent again (`deduplicated`).
 */
import { browserApi, unwrap } from "./browser-api";
import type { Asset } from "./lab";

export async function sha256Hex(data: Blob | ArrayBuffer): Promise<string> {
  const bytes = data instanceof Blob ? await data.arrayBuffer() : data;
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
}

/** When the browser does not say. */
const MIMES: Record<string, string> = {
  png: "image/png",
  jpg: "image/jpeg",
  jpeg: "image/jpeg",
  webp: "image/webp",
  mp4: "video/mp4",
  mov: "video/quicktime",
  webm: "video/webm",
  mp3: "audio/mpeg",
  m4a: "audio/mp4",
  wav: "audio/wav",
  ogg: "audio/ogg",
  flac: "audio/flac",
};

/** Mime of a file; the API derives the asset's kind from it. */
export function fileMime(file: Pick<File, "type" | "name">): string {
  if (file.type) return file.type;
  const ext = file.name.split(".").pop()?.toLowerCase() ?? "";
  return MIMES[ext] ?? "application/octet-stream";
}

function key(): { "Idempotency-Key": string } {
  return { "Idempotency-Key": crypto.randomUUID() };
}

export async function uploadFile(file: File): Promise<Asset> {
  const sha256 = await sha256Hex(file);
  const mime = fileMime(file);
  const ticket = unwrap(
    await browserApi.POST("/api/v1/assets/uploads", {
      params: { header: key() },
      body: { sha256, mime, bytes: file.size },
    }),
  );
  if (ticket.asset) return ticket.asset;
  if (!ticket.upload || !ticket.upload_id) throw new Error("the API gave no upload URL");
  // The object store is another origin; its presigned URL is the only credential sent.
  const put = await fetch(ticket.upload.url, {
    method: "PUT",
    headers: ticket.upload.headers,
    body: file,
  });
  if (!put.ok) throw new Error(`l’envoi du fichier a échoué (HTTP ${put.status})`);
  const done = unwrap(
    await browserApi.POST("/api/v1/assets/uploads/{upload_id}/complete", {
      params: { path: { upload_id: ticket.upload_id }, header: key() },
    }),
  );
  return done.asset;
}
