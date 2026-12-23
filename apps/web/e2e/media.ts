/**
 * Media checks of docs/plan.md section 19 in the browser tests: the fake back ends' visual
 * fingerprint (a TypeScript mirror of `studio_core/media/fingerprint.py`), the bytes behind a
 * displayed image, and their pixels.
 *
 * The asset content URL redirects to the object store, another origin: a canvas fed with the
 * displayed `<img>` would be tainted. So the bytes are fetched on the test's side (with the
 * page's session) and decoded in the page from memory.
 */
import { createHash } from "node:crypto";
import { deflateSync } from "node:zlib";
import { type Locator, type Page, expect } from "@playwright/test";

export type RGB = [number, number, number];

const BAND_CELLS = 8;
const HEX64 = /^[0-9a-f]{64}$/;

export function sha256Hex(data: Buffer | string): string {
  return createHash("sha256").update(data).digest("hex");
}

/** `studio_core.media.synth.color_from` for a hex digest. */
export function colorFrom(hex: string): RGB {
  const [r, g, b] = [0, 2, 4].map((i) => parseInt(hex.slice(i, i + 2), 16));
  return [64 + (r! >> 1), 64 + (g! >> 1), 64 + (b! >> 1)];
}

function digest(value: string | null): Buffer {
  if (value === null) return Buffer.alloc(32);
  if (HEX64.test(value)) return Buffer.from(value, "hex");
  return createHash("sha256").update(value, "utf8").digest();
}

export function fingerprintText(prompt: string, instruction = ""): string {
  return instruction ? `${prompt}\n${instruction}` : prompt;
}

/** Background colour of output `index`: from the prompt, the first reference and the index. */
export function fingerprintColour(text: string, firstRefSha256: string | null, index: number): RGB {
  const a = createHash("sha256").update(text, "utf8").digest();
  const b = digest(firstRefSha256);
  const mixed = Buffer.from(a.map((byte, i) => byte ^ b[i]!));
  const at = Buffer.alloc(4);
  at.writeUInt32BE(index);
  return colorFrom(sha256Hex(Buffer.concat([mixed, at])));
}

/** The 8 cells of the band: index, 4 nibbles of the spec hash, parity, 0 and 15. */
export function bandValues(index: number, specHash: string): number[] {
  const nibbles = [...specHash.slice(0, 4)].map((c) => parseInt(c, 16));
  const parity = nibbles.reduce((p, n) => p ^ n, index);
  return [index, ...nibbles, parity, 0, 15];
}

export function grey(value: number): RGB {
  const level = 8 + 16 * value;
  return [level, level, level];
}

/** Centres of the 8 band cells of a `width` × `height` fingerprint. */
export function bandCentres(width: number, height: number): [number, number][] {
  const bandH = Math.max(8, Math.floor(height / 10));
  const cellW = Math.floor(width / BAND_CELLS);
  const top = height - bandH;
  return Array.from({ length: BAND_CELLS }, (_, i) => {
    const w = i < BAND_CELLS - 1 ? cellW : width - i * cellW;
    return [i * cellW + Math.floor(w / 2), top + Math.floor(bandH / 2)];
  });
}

/** JSON with sorted keys and no whitespace: `studio_core.providers.base.canonical_json`. */
export function canonicalJson(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(canonicalJson).join(",")}]`;
  if (value !== null && typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>).sort(([a], [b]) =>
      a < b ? -1 : a > b ? 1 : 0,
    );
    return `{${entries.map(([k, v]) => `${JSON.stringify(k)}:${canonicalJson(v)}`).join(",")}}`;
  }
  return JSON.stringify(value);
}

// ---------------------------------------------------------------- audio
/** `fingerprint_frequency`: the dominant frequency (Hz) of fake audio output `index`. */
export function fingerprintFrequency(text: string, index: number): number {
  const suffix = Buffer.alloc(4);
  suffix.writeUInt32BE(index);
  const d = createHash("sha256")
    .update(Buffer.concat([Buffer.from(text, "utf8"), suffix]))
    .digest();
  return 300 + (d.readUInt32BE(0) % 37) * 50;
}

/** What a mono 16-bit WAV holds: rate, duration, and the frequency of its sine (zero
 * crossings, as `tone_frequency` reads it). */
export function readWavTone(wav: Buffer): { rate: number; durationS: number; frequency: number } {
  if (wav.toString("ascii", 0, 4) !== "RIFF" || wav.toString("ascii", 8, 12) !== "WAVE")
    throw new Error("not a WAV file");
  let offset = 12;
  let rate = 0;
  let data: Buffer | null = null;
  while (offset + 8 <= wav.length) {
    const id = wav.toString("ascii", offset, offset + 4);
    const size = wav.readUInt32LE(offset + 4);
    const body = wav.subarray(offset + 8, offset + 8 + size);
    if (id === "fmt ") {
      if (body.readUInt16LE(2) !== 1 || body.readUInt16LE(14) !== 16)
        throw new Error("expected a mono 16-bit WAV");
      rate = body.readUInt32LE(4);
    } else if (id === "data") data = body;
    offset += 8 + size + (size % 2);
  }
  if (!rate || !data) throw new Error("WAV without fmt or data");
  const samples = data.length / 2;
  let crossings = 0;
  for (let i = 1; i < samples; i++)
    if (data.readInt16LE((i - 1) * 2) < 0 !== data.readInt16LE(i * 2) < 0) crossings += 1;
  return { rate, durationS: samples / rate, frequency: (crossings * rate) / (2 * samples) };
}

// ---------------------------------------------------------------- bytes and pixels
/** The bytes behind `src` (an asset URL of the page), redirects followed. A connection reset
 * by the dev server (seen once in CI, on a busy runner) is retried; an HTTP error is not. */
export async function fetchBytes(page: Page, src: string): Promise<Buffer> {
  const url = new URL(src, page.url()).toString();
  for (let attempt = 1; ; attempt++) {
    try {
      const response = await page.request.get(url);
      if (!response.ok()) throw new Error(`GET ${src}: ${response.status()}`);
      return await response.body();
    } catch (error) {
      const reset = error instanceof Error && /ECONNRESET|socket hang up/.test(error.message);
      if (!reset || attempt >= 3) throw error;
      await page.waitForTimeout(250 * attempt);
    }
  }
}

/** Decodes `bytes` in the page; returns the size and the colour at each point. */
export async function pixels(
  page: Page,
  bytes: Buffer,
  points: readonly [number, number][] | "centre",
): Promise<{ width: number; height: number; colours: RGB[] }> {
  return page.evaluate(
    async ({ base64, points }) => {
      const data = Uint8Array.from(atob(base64), (c) => c.charCodeAt(0));
      const bitmap = await createImageBitmap(new Blob([data]));
      const canvas = new OffscreenCanvas(bitmap.width, bitmap.height);
      const context = canvas.getContext("2d")!;
      context.drawImage(bitmap, 0, 0);
      const at: readonly [number, number][] =
        points === "centre" ? [[bitmap.width >> 1, bitmap.height >> 1]] : points;
      const colours = at.map(([x, y]) => {
        const [r, g, b] = context.getImageData(x, y, 1, 1).data;
        return [r!, g!, b!] as [number, number, number];
      });
      return { width: bitmap.width, height: bitmap.height, colours };
    },
    { base64: bytes.toString("base64"), points },
  );
}

/** Decodes a video's `bytes` in the page (a blob of its own origin, so its pixels can be
 * read), seeks to `atS` and returns its size, duration and the colour at its centre. */
export async function videoFrame(
  page: Page,
  bytes: Buffer,
  atS: number,
): Promise<{ width: number; height: number; durationS: number; centre: RGB }> {
  return page.evaluate(
    async ({ base64, atS }) => {
      const data = Uint8Array.from(atob(base64), (c) => c.charCodeAt(0));
      const url = URL.createObjectURL(new Blob([data]));
      const video = document.createElement("video");
      video.muted = true;
      video.preload = "auto";
      try {
        await new Promise<void>((resolve, reject) => {
          video.onloadeddata = () => resolve();
          video.onerror = () => reject(new Error("the video does not decode"));
          video.src = url;
        });
        await new Promise<void>((resolve) => {
          video.onseeked = () => resolve();
          video.currentTime = atS;
        });
        const canvas = new OffscreenCanvas(video.videoWidth, video.videoHeight);
        const context = canvas.getContext("2d")!;
        context.drawImage(video, 0, 0);
        const [r, g, b] = context.getImageData(
          video.videoWidth >> 1,
          video.videoHeight >> 1,
          1,
          1,
        ).data;
        return {
          width: video.videoWidth,
          height: video.videoHeight,
          durationS: video.duration,
          centre: [r!, g!, b!] as [number, number, number],
        };
      } finally {
        URL.revokeObjectURL(url);
      }
    },
    { base64: bytes.toString("base64"), atS },
  );
}

/** Size of the image an `<img>` shows, once decoded. */
export async function displayedSize(img: Locator): Promise<{ width: number; height: number }> {
  return img.evaluate(async (node: HTMLImageElement) => {
    await node.decode();
    return { width: node.naturalWidth, height: node.naturalHeight };
  });
}

export function closeTo(actual: RGB, expected: RGB, tolerance: number): boolean {
  return actual.every((v, i) => Math.abs(v - expected[i]!) <= tolerance);
}

// ---------------------------------------------------------------- PNG fixture
const CRC_TABLE = Array.from({ length: 256 }, (_, n) => {
  let c = n;
  for (let k = 0; k < 8; k += 1) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
  return c >>> 0;
});

function crc32(data: Buffer): number {
  let c = 0xffffffff;
  for (const byte of data) c = CRC_TABLE[(c ^ byte) & 0xff]! ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

function chunk(type: string, data: Buffer): Buffer {
  const length = Buffer.alloc(4);
  length.writeUInt32BE(data.length);
  const body = Buffer.concat([Buffer.from(type, "ascii"), data]);
  const crc = Buffer.alloc(4);
  crc.writeUInt32BE(crc32(body));
  return Buffer.concat([length, body, crc]);
}

/** A solid RGB PNG, as a file to import. */
export function solidPng(width: number, height: number, [r, g, b]: RGB): Buffer {
  const header = Buffer.alloc(13);
  header.writeUInt32BE(width, 0);
  header.writeUInt32BE(height, 4);
  header.writeUInt8(8, 8); // bit depth
  header.writeUInt8(2, 9); // truecolour
  const row = Buffer.alloc(1 + width * 3);
  for (let x = 0; x < width; x += 1) row.set([r, g, b], 1 + x * 3);
  const raw = Buffer.concat(Array.from({ length: height }, () => row));
  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk("IHDR", header),
    chunk("IDAT", deflateSync(raw)),
    chunk("IEND", Buffer.alloc(0)),
  ]);
}

/** Press at the first point, go through the others, release: fractions of the picture. */
export async function draw(page: Page, layer: Locator, points: [number, number][]) {
  const box = (await layer.boundingBox())!;
  const at = ([x, y]: [number, number]) => [box.x + x * box.width, box.y + y * box.height] as const;
  await page.mouse.move(...at(points[0]!));
  await page.mouse.down();
  for (const p of points.slice(1)) await page.mouse.move(...at(p), { steps: 6 });
  await page.mouse.up();
  await expect(layer).toHaveAttribute("data-drawn", "true");
}
