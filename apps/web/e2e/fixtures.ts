import type { Locator, Page } from "@playwright/test";
import type { components } from "@studio/ts-types/api";

type CapsuleItem = components["schemas"]["CapsuleItemOut"];

/** A capsule reference of Mira's; the demo seed has no media, so tests serve their own. */
export function capsuleItem({
  id,
  assetId,
  anchor = false,
  width = 512,
  height = 512,
}: {
  id: string;
  assetId: string;
  anchor?: boolean;
  width?: number;
  height?: number;
}): CapsuleItem {
  return {
    id,
    entity_id: "00000000-0000-4000-8000-000000000001",
    role: anchor ? "anchor" : "view",
    status: "approved",
    is_anchor: anchor,
    tags: [],
    view_yaw: 0,
    view_pitch: 0,
    outfit_slug: "yellow-raincoat",
    embedding_model: null,
    approved_at: "2026-01-01T00:00:00Z",
    created_at: "2026-01-01T00:00:00Z",
    asset: {
      id: assetId,
      sha256: "0".repeat(64),
      kind: "image",
      mime: "image/svg+xml",
      bytes: 1,
      width,
      height,
      duration_ms: null,
      fps: null,
      thumbnail_asset_id: null,
      meta: {},
      created_at: "2026-01-01T00:00:00Z",
    },
  };
}

/** Serves the capsule of every entity. */
export async function routeCapsule(page: Page, items: CapsuleItem[]) {
  await page.route(/\/api\/v1\/entities\/[^/]+\/capsule(\?|$)/, (route) =>
    route.fulfill({ json: { items, next_cursor: null } }),
  );
}

/**
 * Serves each asset as a solid colour (the fake colour fingerprint of docs/plan.md 19), at its
 * size; unknown assets get a 404.
 */
export async function routeSolidImages(
  page: Page,
  images: Record<string, { colour: string; width: number; height: number }>,
) {
  await page.route(/\/api\/v1\/assets\/([^/]+)\/content$/, (route) => {
    const id = /assets\/([^/]+)\/content/.exec(route.request().url())?.[1] ?? "";
    const image = images[id];
    if (!image) return route.fulfill({ status: 404, body: "" });
    const { colour, width, height } = image;
    return route.fulfill({
      contentType: "image/svg+xml",
      body: `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}"><rect width="100%" height="100%" fill="${colour}"/></svg>`,
    });
  });
}

/** Colour at the centre of a displayed image, as `#rrggbb`. */
export async function centreColour(img: Locator): Promise<string> {
  return img.evaluate(async (node: HTMLImageElement) => {
    await node.decode();
    const canvas = document.createElement("canvas");
    canvas.width = node.naturalWidth || 1;
    canvas.height = node.naturalHeight || 1;
    const context = canvas.getContext("2d")!;
    context.drawImage(node, 0, 0, canvas.width, canvas.height);
    const [r, g, b] = context.getImageData(canvas.width >> 1, canvas.height >> 1, 1, 1).data;
    return `#${[r, g, b].map((v) => v!.toString(16).padStart(2, "0")).join("")}`;
  });
}
