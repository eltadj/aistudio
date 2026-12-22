/**
 * S2 Start and S1 Home (docs/plan.md 17.5, ticket L2-10): what the universe form sends and
 * what the home page says. Pure functions; the hooks are in start-queries.ts.
 */

import type { MediaItem } from "./media";

/** Frame formats offered for a new universe (the episodes' aspect ratio). */
export const UNIVERSE_FORMATS = ["9:16", "16:9", "1:1", "4:3", "3:4"] as const;
export type UniverseFormat = (typeof UNIVERSE_FORMATS)[number];

export const EPISODE_SECONDS = { min: 10, max: 600, default: 45 } as const;
export const MAX_STYLE_IMAGES = 3;
const SLUG_MAX = 60;

/** A slug the API accepts (`^[a-z0-9][a-z0-9-]*$`), from a name in any language. */
export function universeSlug(name: string): string {
  const slug = name
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, SLUG_MAX)
    .replace(/-+$/, "");
  return slug || "univers";
}

export interface StyleImage {
  asset_id: string;
  sha256: string;
  width: number | null;
  height: number | null;
}

export interface UniverseForm {
  name: string;
  logline: string;
  format: UniverseFormat;
  episodeSeconds: number;
  artDirection: string;
  styleImages: StyleImage[];
}

export const EMPTY_FORM: UniverseForm = {
  name: "",
  logline: "",
  format: "9:16",
  episodeSeconds: EPISODE_SECONDS.default,
  artDirection: "",
  styleImages: [],
};

export type FormErrors = Partial<Record<"name" | "episodeSeconds" | "styleImages", string>>;

export function formErrors(form: UniverseForm): FormErrors {
  const errors: FormErrors = {};
  if (!form.name.trim()) errors.name = "Donnez un nom à l’univers.";
  const s = form.episodeSeconds;
  if (!Number.isInteger(s) || s < EPISODE_SECONDS.min || s > EPISODE_SECONDS.max) {
    errors.episodeSeconds = `Entre ${EPISODE_SECONDS.min} et ${EPISODE_SECONDS.max} secondes.`;
  }
  if (form.styleImages.length > MAX_STYLE_IMAGES) {
    errors.styleImages = `${MAX_STYLE_IMAGES} images de style au plus.`;
  }
  return errors;
}

/** `universes.style`: the frame format, the episode length, the art direction (`guide`) and
 * its style images (`anchors`); Claude's art director reads it as the universe's style. */
export function universeStyle(form: UniverseForm): Record<string, unknown> {
  const style: Record<string, unknown> = {
    format: form.format,
    episode_s: form.episodeSeconds,
  };
  const guide = form.artDirection.trim();
  if (guide) style.guide = guide;
  if (form.styleImages.length) {
    style.anchors = form.styleImages.map((image) => ({ ...image }));
  }
  return style;
}

/** The style images of a universe, as the viewer shows them (ST-24). */
export function styleMedia(
  style: Record<string, unknown>,
  srcOf: (assetId: string) => string,
): MediaItem[] {
  const anchors = Array.isArray(style.anchors) ? (style.anchors as Partial<StyleImage>[]) : [];
  return anchors.flatMap(({ asset_id: id, sha256, width, height }, i) =>
    id
      ? [
          {
            id,
            assetId: id,
            kind: "image" as const,
            label: `Image de style ${i + 1}`,
            src: srcOf(id),
            thumbSrc: null,
            width: width ?? null,
            height: height ?? null,
            durationMs: null,
            fps: null,
            mime: null,
            bytes: null,
            sha256: sha256 ?? null,
          },
        ]
      : [],
  );
}

/** The body of `POST /universes`; the logline opens the bible. */
export function universeBody(form: UniverseForm, slug = universeSlug(form.name)) {
  const logline = form.logline.trim();
  return {
    slug,
    name: form.name.trim(),
    bible_md: logline ? `${logline}\n` : "",
    style: universeStyle(form),
  };
}

/** The line shown under a universe's name: its bible's first paragraph, cut at `max`. */
export function loglineOf(bible: string, max = 140): string {
  const paragraph = (bible.trim().split(/\n\s*\n/)[0] ?? "")
    .replace(/^#+\s*/, "")
    .replace(/\s+/g, " ")
    .trim();
  if (paragraph.length <= max) return paragraph;
  const cut = paragraph.slice(0, max);
  const space = cut.lastIndexOf(" ");
  return `${(space > max / 2 ? cut.slice(0, space) : cut).replace(/[\s,;:.]+$/, "")}…`;
}

/** The next slug to try after a taken one: name-2, name-3… */
export function nextSlug(slug: string): string {
  const match = /^(.*)-(\d+)$/.exec(slug);
  if (match && Number(match[2]) >= 2) return `${match[1]}-${Number(match[2]) + 1}`;
  return `${slug.slice(0, SLUG_MAX - 2)}-2`;
}

/** « Bonjour » until 6 pm, « Bonsoir » after (and before 5 am). */
export function greeting(now: Date): string {
  const h = now.getHours();
  return h >= 5 && h < 18 ? "Bonjour" : "Bonsoir";
}
