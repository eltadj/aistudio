/**
 * Library (docs/plan.md 17.5, S8; U1-07): entity cards and their filters. The filters live in
 * the URL (`?kind=&lifecycle=&tag=&q=`), so a filtered library can be shared and survives a
 * reload; values equal to the defaults are left out.
 */
import type { components } from "@studio/ts-types/api";
import { assetContentUrl } from "./browser-api";
import { KIND_LABELS } from "./canon";
import { LIFECYCLES, type Lifecycle } from "./lifecycle";

export type LibraryEntity = components["schemas"]["LibraryEntityOut"];
export type LibraryFacets = components["schemas"]["LibraryFacetsOut"];

export interface LibraryFilters {
  /** One kind, or every kind. */
  kind: string | null;
  lifecycles: Lifecycle[];
  /** Every tag must be on the entity. */
  tags: string[];
  q: string;
}

/** Everything a person works on; the archive is asked for (ST-21: a draft made in the Lab is in
 * the library from its first image). */
export const DEFAULT_LIFECYCLES: readonly Lifecycle[] = [
  "draft",
  "candidate",
  "approved",
  "canonical",
];

/** What a person asks of the library: the five lifecycles in three words (ST-21). */
export const LIBRARY_VIEWS = [
  { id: "all", label: "Tout", lifecycles: DEFAULT_LIFECYCLES },
  { id: "canon", label: "Au canon", lifecycles: ["approved", "canonical"] },
  { id: "progress", label: "En cours", lifecycles: ["draft", "candidate"] },
  { id: "archived", label: "Archivés", lifecycles: ["archived"] },
] as const satisfies readonly { id: string; label: string; lifecycles: readonly Lifecycle[] }[];
export type LibraryView = (typeof LIBRARY_VIEWS)[number]["id"];

/** The view the filters are, or null for a hand-written URL. */
export function libraryView(filters: Pick<LibraryFilters, "lifecycles">): LibraryView | null {
  return LIBRARY_VIEWS.find((v) => sameSet(v.lifecycles, filters.lifecycles))?.id ?? null;
}

/** Kinds offered as tabs even when empty; the others appear once an entity has them. */
export const MAIN_KINDS = ["character", "location", "prop", "outfit", "voice"] as const;

export const DEFAULT_FILTERS: LibraryFilters = {
  kind: null,
  lifecycles: [...DEFAULT_LIFECYCLES],
  tags: [],
  q: "",
};

function sameSet(a: readonly string[], b: readonly string[]): boolean {
  return a.length === b.length && a.every((x) => b.includes(x));
}

/** Filters read from the URL; unknown kinds and lifecycles are dropped. */
export function parseFilters(params: URLSearchParams): LibraryFilters {
  const kind = params.get("kind");
  const asked = params.getAll("lifecycle");
  const lifecycles = LIFECYCLES.filter((l) => asked.includes(l));
  return {
    kind: kind && kind in KIND_LABELS ? kind : null,
    lifecycles: asked.length ? lifecycles : [...DEFAULT_LIFECYCLES],
    tags: [...new Set(params.getAll("tag").filter(Boolean))],
    q: params.get("q") ?? "",
  };
}

/** The URL query for `filters`, defaults left out ("" when nothing is filtered). */
export function filtersToSearch(filters: LibraryFilters): string {
  const params = new URLSearchParams();
  if (filters.kind) params.set("kind", filters.kind);
  if (!sameSet(filters.lifecycles, DEFAULT_LIFECYCLES)) {
    // Nothing ticked is kept as such: the grid then says so instead of showing everything.
    if (filters.lifecycles.length === 0) params.append("lifecycle", "none");
    for (const l of LIFECYCLES) if (filters.lifecycles.includes(l)) params.append("lifecycle", l);
  }
  for (const tag of filters.tags) params.append("tag", tag);
  if (filters.q.trim()) params.set("q", filters.q.trim());
  const search = params.toString();
  return search ? `?${search}` : "";
}

export function isFiltered(filters: LibraryFilters): boolean {
  return filtersToSearch({ ...filters, kind: null }) !== "";
}

/** Query of `GET /universes/{id}/entities` for the filters. */
export function libraryQuery(filters: LibraryFilters) {
  return {
    ...(filters.kind ? { kind: [filters.kind] } : {}),
    lifecycle: filters.lifecycles,
    ...(filters.tags.length ? { tag: filters.tags } : {}),
    ...(filters.q.trim() ? { q: filters.q.trim() } : {}),
  };
}

export function toggle<T>(list: readonly T[], value: T): T[] {
  return list.includes(value) ? list.filter((v) => v !== value) : [...list, value];
}

/** Kind tabs: the main kinds, then any other kind some entity has, with their counts. */
export function kindTabs(facets: LibraryFacets | undefined): { kind: string; count: number }[] {
  const counts = facets?.kinds ?? {};
  const others = Object.keys(KIND_LABELS).filter(
    (k) => !(MAIN_KINDS as readonly string[]).includes(k) && (counts[k] ?? 0) > 0,
  );
  return [...MAIN_KINDS, ...others].map((kind) => ({ kind, count: counts[kind] ?? 0 }));
}

export function thumbnailUrl(entity: Pick<LibraryEntity, "thumbnail_asset_id">): string | null {
  return entity.thumbnail_asset_id ? assetContentUrl(entity.thumbnail_asset_id) : null;
}

/** Ratio of the main image, or the card's 3:4 when there is none. */
export function thumbnailRatio(
  entity: Pick<LibraryEntity, "thumbnail_width" | "thumbnail_height">,
): number {
  const { thumbnail_width: w, thumbnail_height: h } = entity;
  return w && h ? w / h : 3 / 4;
}

/** The card's line under the name: what backs the entity. */
export function capsuleLine(
  entity: Pick<LibraryEntity, "references" | "anchors" | "candidates">,
): string {
  const parts: string[] = [];
  if (entity.references) {
    parts.push(`${entity.references} réf.`);
    if (entity.anchors) parts.push(`${entity.anchors} officielle${entity.anchors > 1 ? "s" : ""}`);
  } else {
    parts.push("Aucune référence");
  }
  if (entity.candidates) parts.push(`${entity.candidates} à valider`);
  return parts.join(" · ");
}
