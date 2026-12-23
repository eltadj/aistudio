/** Media shown by the cards, the gallery and the viewer (docs/plan.md 17.13). */
import type { components } from "@studio/ts-types/api";

export type MediaKind = "image" | "video" | "audio";

type DialogueLine = components["schemas"]["DialogueLine"];

export interface MediaItem {
  id: string;
  kind: MediaKind;
  label: string;
  /** Full media (`GET /assets/{id}/content`), for the viewer and hover playback. */
  src: string;
  /** Thumbnail for the grids; images fall back to `src`. */
  thumbSrc: string | null;
  width: number | null;
  height: number | null;
  durationMs: number | null;
  fps: number | null;
  mime: string | null;
  bytes: number | null;
  sha256: string | null;
  /** The stored asset, when known: the viewer offers its download (ST-18). */
  assetId?: string | null;
  /** The Lab output it is, when it is one: added to the references with its metadata. */
  outputId?: string | null;
  /** The generation that made it, when known: the comparison reads its prompt and settings. */
  generationId?: string | null;
  /** The entity it shows, when known: « Ajouter aux références » proposes it first. */
  entityId?: string | null;
  /** The take of an episode it is: its zone tool notes what is wrong (M7-02), a clip of the
   * Lab is changed. */
  take?: { id: string; episodeId: string; lines: readonly DialogueLine[] } | null;
}

/** Ratio drawn for audio, which has no picture: a waveform band. */
export const AUDIO_RATIO = 16 / 9;

/** Width / height at the media's real ratio; square when unknown. */
export function mediaRatio(item: Pick<MediaItem, "kind" | "width" | "height">): number {
  if (item.kind === "audio") return AUDIO_RATIO;
  return item.width && item.height ? item.width / item.height : 1;
}

/** Size of a box of ratio `ratio` that fits in a `width` × `height` cell. */
export function fitBox(
  ratio: number,
  width: number,
  height: number,
): { width: number; height: number } {
  return ratio >= width / height
    ? { width, height: width / ratio }
    : { width: height * ratio, height };
}

/** "0:04", "1:02", "1:02:03". */
export function formatDuration(ms: number | null): string {
  if (ms === null || !Number.isFinite(ms) || ms < 0) return "—";
  const total = Math.floor(ms / 1000);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = String(total % 60).padStart(2, "0");
  return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${s}` : `${m}:${s}`;
}

const UNITS = ["o", "Ko", "Mo", "Go"];

/** "512 o", "1,5 Mo" (French units, decimal comma). */
export function formatBytes(bytes: number | null): string {
  if (bytes === null || bytes < 0) return "—";
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < UNITS.length - 1) {
    value /= 1024;
    unit += 1;
  }
  const text = unit === 0 ? String(value) : value.toFixed(1).replace(".", ",");
  return `${text}\u202f${UNITS[unit]}`;
}

/**
 * Containers store frame times in milliseconds (WebM always, MP4 usually), cut short: at
 * 12 fps the second frame starts at 0.083 s, not 1/12 s.
 */
const TIMESTAMP_UNIT_S = 0.001;

/**
 * Frame shown at `time` (0-based): the frame whose interval contains it. A frame's own start
 * time, as `requestVideoFrameCallback` reports it, counts as that frame despite the rounding.
 */
export function frameAt(time: number, fps: number): number {
  return Math.max(0, Math.floor((time + TIMESTAMP_UNIT_S) * fps));
}

/**
 * Time to seek to for the frame `steps` away from the one at `time`: the middle of that
 * frame, so the decoder never lands on a boundary between two frames.
 */
export function stepFrame(time: number, fps: number, steps: number, duration: number): number {
  const last = Math.max(0, Math.ceil(duration * fps - 1e-6) - 1);
  const target = Math.min(last, Math.max(0, frameAt(time, fps) + steps));
  return (target + 0.5) / fps;
}

/** Viewer zoom: 1 fits the media in the stage. */
export const ZOOM = { min: 1, max: 8, step: 1.25 } as const;

export function clampZoom(zoom: number): number {
  return Math.min(ZOOM.max, Math.max(ZOOM.min, zoom));
}

export function nextZoom(zoom: number, direction: 1 | -1): number {
  const next = direction > 0 ? zoom * ZOOM.step : zoom / ZOOM.step;
  // Snap to fit when close, so "zoom out" always comes back to exactly 1.
  return Math.abs(next - 1) < 0.01 ? 1 : clampZoom(next);
}

/** Columns of a gallery: as many cells of at least `minCell` px as fit. */
export function galleryColumns(width: number, minCell: number, gap: number): number {
  if (width <= 0) return 1;
  return Math.max(1, Math.floor((width + gap) / (minCell + gap)));
}

/** Frame rate assumed for a video whose probe gave none (the generators' usual rate). */
export const DEFAULT_FPS = 24;
