import { readFileSync } from "node:fs";
import path from "node:path";
import type { Locator, Page, Route } from "@playwright/test";
import type { components } from "@studio/ts-types/api";

type CapsuleItem = components["schemas"]["CapsuleItemOut"];

/** A capsule reference of Mira's; the demo seed has no media, so tests serve their own. */
export function capsuleItem({
  id,
  assetId,
  anchor = false,
  kind = "image",
  width = 512,
  height = 512,
  durationMs = null,
  fps = null,
  mime = "image/svg+xml",
}: {
  id: string;
  assetId: string;
  anchor?: boolean;
  kind?: "image" | "video" | "audio";
  width?: number | null;
  height?: number | null;
  durationMs?: number | null;
  fps?: number | null;
  mime?: string;
}): CapsuleItem {
  return {
    id,
    entity_id: "00000000-0000-4000-8000-000000000001",
    role: anchor ? "anchor" : kind === "audio" ? "voice" : kind === "video" ? "motion" : "view",
    status: "approved",
    is_anchor: anchor,
    tags: [],
    view_yaw: kind === "image" ? 0 : null,
    view_pitch: 0,
    outfit_slug: "yellow-raincoat",
    embedding_model: null,
    attrs: { ir_version: "1", view_yaw: kind === "image" ? 0 : null },
    source_output_id: null,
    from_take: null,
    approved_at: "2026-01-01T00:00:00Z",
    created_at: "2026-01-01T00:00:00Z",
    asset: {
      id: assetId,
      sha256: "0".repeat(64),
      kind,
      mime,
      bytes: 1,
      width,
      height,
      duration_ms: durationMs,
      fps,
      thumbnail_asset_id: null,
      meta: {},
      created_at: "2026-01-01T00:00:00Z",
    },
  };
}

/** 12 frames at 12 fps, 72 × 128, each of another colour (hue turns 30° a frame). */
export const FRAMES_WEBM = readFileSync(path.join(import.meta.dirname, "media", "frames.webm"));

/** A sine tone as 16-bit mono WAV. */
export function wavTone(seconds: number, frequency = 440, rate = 8000): Buffer {
  const samples = Math.round(seconds * rate);
  const data = Buffer.alloc(samples * 2);
  for (let i = 0; i < samples; i += 1) {
    data.writeInt16LE(Math.round(Math.sin((2 * Math.PI * frequency * i) / rate) * 12000), i * 2);
  }
  const header = Buffer.alloc(44);
  header.write("RIFF", 0);
  header.writeUInt32LE(36 + data.length, 4);
  header.write("WAVEfmt ", 8);
  header.writeUInt32LE(16, 16);
  header.writeUInt16LE(1, 20); // PCM
  header.writeUInt16LE(1, 22); // mono
  header.writeUInt32LE(rate, 24);
  header.writeUInt32LE(rate * 2, 28);
  header.writeUInt16LE(2, 32);
  header.writeUInt16LE(16, 34);
  header.write("data", 36);
  header.writeUInt32LE(data.length, 40);
  return Buffer.concat([header, data]);
}

/** Serves the capsule of every entity. */
export async function routeCapsule(page: Page, items: CapsuleItem[]) {
  await page.route(/\/api\/v1\/entities\/[^/]+\/capsule(\?|$)/, (route) =>
    route.fulfill({ json: { items, next_cursor: null } }),
  );
}

/** Answers byte ranges as object storage does: media elements need them to seek. */
function fulfillBytes(route: Route, body: Buffer, contentType: string) {
  const range = /bytes=(\d*)-(\d*)/.exec(route.request().headers()["range"] ?? "");
  if (!range) {
    return route.fulfill({ contentType, body, headers: { "accept-ranges": "bytes" } });
  }
  const start = range[1] ? Number(range[1]) : 0;
  const end = range[2] ? Math.min(Number(range[2]), body.length - 1) : body.length - 1;
  return route.fulfill({
    status: 206,
    contentType,
    body: body.subarray(start, end + 1),
    headers: {
      "accept-ranges": "bytes",
      "content-range": `bytes ${start}-${end}/${body.length}`,
    },
  });
}

type Served =
  { colour: string; width: number; height: number } | { body: Buffer; contentType: string };

/**
 * Serves each asset: images as a solid colour (the fake colour fingerprint of docs/plan.md 19)
 * at their size, or given bytes; unknown assets get a 404.
 */
export async function routeSolidImages(page: Page, assets: Record<string, Served>) {
  await page.route(/\/api\/v1\/assets\/([^/]+)\/content$/, (route) => {
    const id = /assets\/([^/]+)\/content/.exec(route.request().url())?.[1] ?? "";
    const asset = assets[id];
    if (!asset) return route.fulfill({ status: 404, body: "" });
    if ("body" in asset) return fulfillBytes(route, asset.body, asset.contentType);
    const { colour, width, height } = asset;
    return route.fulfill({
      contentType: "image/svg+xml",
      body: `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}"><rect width="100%" height="100%" fill="${colour}"/></svg>`,
    });
  });
}

/** Colour at the centre of a displayed image or of the video's current frame, as `#rrggbb`. */
export async function centreColour(media: Locator): Promise<string> {
  return media.evaluate(async (node: HTMLImageElement | HTMLVideoElement) => {
    if (node instanceof HTMLImageElement) await node.decode();
    const width = node instanceof HTMLVideoElement ? node.videoWidth : node.naturalWidth;
    const height = node instanceof HTMLVideoElement ? node.videoHeight : node.naturalHeight;
    const canvas = document.createElement("canvas");
    canvas.width = width || 1;
    canvas.height = height || 1;
    const context = canvas.getContext("2d")!;
    context.drawImage(node, 0, 0, canvas.width, canvas.height);
    const [r, g, b] = context.getImageData(canvas.width >> 1, canvas.height >> 1, 1, 1).data;
    return `#${[r, g, b].map((v) => v!.toString(16).padStart(2, "0")).join("")}`;
  });
}

/** Serves a capsule of `total` images in pages of `size`, with cursors. */
export async function routeCapsulePages(page: Page, total: number, size: number) {
  await page.route(/\/api\/v1\/entities\/[^/]+\/capsule(\?|$)/, (route) => {
    const url = new URL(route.request().url());
    const start = Number(url.searchParams.get("cursor") ?? 0);
    const end = Math.min(total, start + size);
    const items = Array.from({ length: end - start }, (_, k) =>
      capsuleItem({
        id: `00000000-0000-4000-9000-${String(start + k).padStart(12, "0")}`,
        assetId: `00000000-0000-4000-a000-${String(start + k).padStart(12, "0")}`,
      }),
    );
    return route.fulfill({ json: { items, next_cursor: end < total ? String(end) : null } });
  });
}
