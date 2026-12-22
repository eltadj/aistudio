/** The gallery of a universe (S11, docs/plan.md 17.5; L2-11): its filters, as the URL says
 * them, and what each output shows. */
import type { components } from "@studio/ts-types/api";
import { formatUsd } from "./format";
import { assetMedia } from "./lab";
import type { MediaItem } from "./media";
import type { SelectedItem } from "./selection";

type Schemas = components["schemas"];
export type GalleryItem = Schemas["GalleryItemOut"];
export type GalleryUse = GalleryItem["use"];
export type SavedFilter = Schemas["SavedFilterOut"];
export type Similar = Schemas["SimilarOut"];
export type SimilarEstimate = Schemas["SimilarEstimateOut"];

export const GALLERY_MEDIA = [
  { value: "image", label: "Images" },
  { value: "video", label: "Vidéos" },
  { value: "audio", label: "Sons" },
] as const;
export const GALLERY_STATES = [
  { value: "all", label: "Tout" },
  { value: "kept", label: "Gardées" },
  { value: "new", label: "À trier" },
  { value: "rejected", label: "Rejetées" },
] as const;
export const GALLERY_USES: { value: GalleryUse; label: string }[] = [
  { value: "reference", label: "Références" },
  { value: "proposed", label: "Proposées en référence" },
  { value: "free", label: "Jamais utilisées" },
];
export const GALLERY_PERIODS = [
  { value: "today", label: "Aujourd’hui", days: 0 },
  { value: "week", label: "7 derniers jours", days: 7 },
  { value: "month", label: "30 derniers jours", days: 30 },
] as const;

export type GalleryMedia = (typeof GALLERY_MEDIA)[number]["value"];
export type GalleryState = (typeof GALLERY_STATES)[number]["value"];
export type GalleryPeriod = (typeof GALLERY_PERIODS)[number]["value"];

export interface GalleryFilters {
  /** Entity ids: what is shown is about every one of them. */
  entity: string[];
  media: GalleryMedia | null;
  state: GalleryState;
  model: string[];
  use: GalleryUse | null;
  cost_min: number | null;
  cost_max: number | null;
  period: GalleryPeriod | null;
  /** "2026-12-01": a day, in the person's time zone; the last one is included. */
  since: string | null;
  until: string | null;
  q: string;
}

export const EMPTY_GALLERY: GalleryFilters = {
  entity: [],
  media: null,
  state: "all",
  model: [],
  use: null,
  cost_min: null,
  cost_max: null,
  period: null,
  since: null,
  until: null,
  q: "",
};

const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
const DAY = /^\d{4}-\d{2}-\d{2}$/;

function known<T extends string>(options: readonly { value: T }[], value: string | null): T | null {
  return options.find((o) => o.value === value)?.value ?? null;
}

function amount(text: string | null): number | null {
  if (text === null || !/^\d+([.,]\d+)?$/.test(text.trim())) return null;
  return Number(text.trim().replace(",", "."));
}

/** The amount typed in a cost box; null when empty or not a number. */
export const parseCost = (text: string): number | null => amount(text);

/** Filters read from the URL; what it says wrong is dropped. */
export function parseGallery(params: URLSearchParams): GalleryFilters {
  const day = (name: string) => {
    const value = params.get(name);
    return value && DAY.test(value) && !Number.isNaN(Date.parse(value)) ? value : null;
  };
  return {
    entity: [...new Set(params.getAll("entity").filter((id) => UUID.test(id)))],
    media: known(GALLERY_MEDIA, params.get("media")),
    state: known(GALLERY_STATES, params.get("state")) ?? "all",
    model: [...new Set(params.getAll("model").filter(Boolean))],
    use: known(GALLERY_USES, params.get("use")),
    cost_min: amount(params.get("cost_min")),
    cost_max: amount(params.get("cost_max")),
    period: known(GALLERY_PERIODS, params.get("period")),
    since: day("since"),
    until: day("until"),
    q: params.get("q") ?? "",
  };
}

/** The URL's query for these filters, defaults left out; `like` keeps « Plus comme celle-ci ». */
export function galleryToSearch(filters: GalleryFilters, like: string | null = null): string {
  const params = new URLSearchParams();
  for (const id of filters.entity) params.append("entity", id);
  if (filters.media) params.set("media", filters.media);
  if (filters.state !== "all") params.set("state", filters.state);
  for (const id of filters.model) params.append("model", id);
  for (const name of ["use", "cost_min", "cost_max", "period", "since", "until"] as const) {
    const value = filters[name];
    if (value !== null) params.set(name, String(value));
  }
  if (filters.q.trim()) params.set("q", filters.q.trim());
  if (like) params.set("like", like);
  const search = params.toString();
  return search ? `?${search}` : "";
}

export function isGalleryFiltered(filters: GalleryFilters): boolean {
  return galleryToSearch(filters) !== "";
}

function midnight(day: string, plus = 0): string {
  const [y, m, d] = day.split("-").map(Number);
  return new Date(y!, m! - 1, d! + plus).toISOString();
}

/** Query of `GET /universes/{id}/gallery`; days become instants in the person's time zone. */
export function galleryQuery(filters: GalleryFilters, now: Date) {
  const days = GALLERY_PERIODS.find((p) => p.value === filters.period)?.days;
  const since =
    days !== undefined
      ? new Date(now.getFullYear(), now.getMonth(), now.getDate() - days).toISOString()
      : filters.since && midnight(filters.since);
  const until = days === undefined && filters.until ? midnight(filters.until, 1) : null;
  const q = filters.q.trim();
  return {
    ...(filters.entity.length ? { entity_id: filters.entity } : {}),
    ...(filters.media ? { media: [filters.media] } : {}),
    ...(filters.state !== "all" ? { state: [filters.state] } : {}),
    ...(filters.model.length ? { backend_id: filters.model } : {}),
    ...(filters.use ? { use: [filters.use] } : {}),
    ...(filters.cost_min !== null ? { cost_min: filters.cost_min } : {}),
    ...(filters.cost_max !== null ? { cost_max: filters.cost_max } : {}),
    ...(since ? { since } : {}),
    ...(until ? { until } : {}),
    ...(q ? { q } : {}),
  };
}

/** A saved filter as the screen's filters. */
export function savedFilters(saved: Pick<SavedFilter, "filters">): GalleryFilters {
  const f = saved.filters;
  return {
    ...EMPTY_GALLERY,
    entity: f.entity ?? [],
    media: f.media?.[0] ?? null,
    state: f.state ?? "all",
    model: f.model ?? [],
    use: f.use ?? null,
    cost_min: f.cost_min ?? null,
    cost_max: f.cost_max ?? null,
    period: f.period ?? null,
    since: f.since ?? null,
    until: f.until ?? null,
    q: f.q ?? "",
  };
}

/** The filters as `POST /universes/{id}/saved-filters` stores them. */
export function toSaved(filters: GalleryFilters): Schemas["SavedFilterIn"]["filters"] {
  return { ...filters, media: filters.media ? [filters.media] : [], q: filters.q.trim() };
}

/** "0,05 $ et plus", "jusqu’à 1,00 $", "de 0,05 $ à 1,00 $"; null without a limit. */
export function costLabel(filters: Pick<GalleryFilters, "cost_min" | "cost_max">): string | null {
  const { cost_min: min, cost_max: max } = filters;
  if (min !== null && max !== null) return `de ${formatUsd(min)} à ${formatUsd(max)}`;
  if (min !== null) return `${formatUsd(min)} et plus`;
  return max !== null ? `jusqu’à ${formatUsd(max)}` : null;
}

const SHORT_DAY = new Intl.DateTimeFormat("fr-FR", {
  day: "numeric",
  month: "short",
  timeZone: "UTC",
});

/** "7 derniers jours", "depuis le 1 déc.", "du 1 déc. au 5 déc."; null without a limit. */
export function dateLabel(
  filters: Pick<GalleryFilters, "period" | "since" | "until">,
): string | null {
  const period = GALLERY_PERIODS.find((p) => p.value === filters.period);
  if (period) return period.label;
  const say = (day: string) => SHORT_DAY.format(new Date(`${day}T00:00:00Z`));
  if (filters.since && filters.until) return `du ${say(filters.since)} au ${say(filters.until)}`;
  if (filters.since) return `depuis le ${say(filters.since)}`;
  return filters.until ? `jusqu’au ${say(filters.until)}` : null;
}

/** An output as the grid and the viewer show it: named by what was asked. */
export function galleryMedia(item: GalleryItem): MediaItem {
  const { output } = item;
  return {
    ...assetMedia(output.asset, galleryLabel(item), output.id),
    outputId: output.id,
    generationId: output.generation_id,
    entityId: item.entity_id,
  };
}

/** "Arthur Penn · A night watchman…": the exploration, then the words asked. */
export function galleryLabel(item: Pick<GalleryItem, "exploration_title" | "prompt">): string {
  return [item.exploration_title, item.prompt.trim()].filter(Boolean).join(" · ") || "Sans titre";
}

/** Only the outputs of a selection: Claude's context may hold other things. */
export function selectedOutputs(items: readonly SelectedItem[]): string[] {
  return items.filter((i) => i.kind === "output").map((i) => i.id);
}

/** The most outputs one grouped action takes (`OutputsBulkIn`). */
export const BULK_MAX = 200;
