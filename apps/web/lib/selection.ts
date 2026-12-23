/**
 * Global selection (docs/plan.md 17.13): what the user has picked on screen. Claude's panel
 * shows it as its context, and it goes with every chat message and `assist` action.
 */
import type { Region } from "@studio/ts-types/ir";
import { createStore, type StoreApi } from "zustand/vanilla";
import type { SubjectKind } from "./copilot";
import type { MediaItem } from "./media";
import type { SpaceId } from "./spaces";

/** Workspace of a chat message (`chat_messages.workspace`). */
export type Workspace = "lab" | "world" | "production";

/** Entities, generation outputs, capsule references (an image of a capsule), and the shots of
 * an episode. */
export type SelectedKind = "entity" | "output" | "reference" | "shot";

export interface SelectedItem {
  kind: SelectedKind;
  id: string;
  /** Name read by screen readers and shown in the thumbnail's tooltip. */
  label: string;
  /** Thumbnail URL; an entity without one shows its initials. */
  thumbUrl: string | null;
  /** Width / height of the media, to draw the thumbnail at its real ratio. */
  ratio: number | null;
  /** What the media is; absent for an entity. */
  media?: MediaItem["kind"];
  /** What the entity is, for what can be asked about it (`lib/copilot.ts`). */
  subject?: SubjectKind;
}

export interface SelectionScope {
  workspace: Workspace | null;
  universeId: string | null;
  explorationId: string | null;
  episodeId: string | null;
  shotId: string | null;
  takeId: string | null;
}

export interface SelectionState extends SelectionScope {
  /** In the order they were picked. */
  items: SelectedItem[];
  /** What the screen shows in large (ST-22): Claude's context while nothing is picked. */
  focus: SelectedItem[];
  region: Region | null;
  /** Item a ⇧ click extends from: the last one clicked without ⇧. */
  anchorId: string | null;
}

export interface SelectionActions {
  /** Plain click: this item alone. */
  select: (item: SelectedItem) => void;
  /** ⌘ or Ctrl click: add the item, or remove it if it is already selected. */
  toggle: (item: SelectedItem) => void;
  /** ⇧ click: the items from the anchor to this one, in the grid's order. */
  extend: (item: SelectedItem, ordered: readonly SelectedItem[]) => void;
  selectAll: (ordered: readonly SelectedItem[]) => void;
  /** Empties the context: what was picked, and what is on screen until it changes. */
  clear: () => void;
  /** Forgets what was picked; what is on screen becomes the context. */
  unpick: () => void;
  setFocus: (items: readonly SelectedItem[]) => void;
  setRegion: (region: Region | null) => void;
  /** Changing universe empties the selection: its items belong to the previous one. */
  setScope: (patch: Partial<SelectionScope>) => void;
}

export type SelectionStore = StoreApi<SelectionState & SelectionActions>;

export const EMPTY_SCOPE: SelectionScope = {
  workspace: null,
  universeId: null,
  explorationId: null,
  episodeId: null,
  shotId: null,
  takeId: null,
};

/** The space on screen decides Claude's role (docs/plan.md 14, revision 2). */
export function workspaceOf(space: SpaceId | null): Workspace | null {
  switch (space) {
    case "lab":
    case "library":
      return "lab";
    case "world":
      return "world";
    case "production":
      return "production";
    default:
      return null;
  }
}

/** A media shown on screen as an item of the selection: a video shows its poster. */
export function mediaSelection(
  kind: SelectedKind,
  item: Pick<MediaItem, "id" | "kind" | "label" | "src" | "thumbSrc" | "width" | "height">,
): SelectedItem {
  return {
    kind,
    id: item.id,
    label: item.label,
    thumbUrl: item.thumbSrc ?? (item.kind === "image" ? item.src : null),
    ratio: item.width && item.height ? item.width / item.height : null,
    media: item.kind,
  };
}

/** What a click does, from its modifier keys. */
export function clickIntent(
  event: Pick<MouseEvent, "shiftKey" | "metaKey" | "ctrlKey">,
): "select" | "toggle" | "extend" {
  if (event.shiftKey) return "extend";
  if (event.metaKey || event.ctrlKey) return "toggle";
  return "select";
}

/** Inclusive range between two items of the grid, or null if either is not in it. */
export function rangeBetween<T extends { id: string }>(
  ordered: readonly T[],
  fromId: string,
  toId: string,
): T[] | null {
  const from = ordered.findIndex((i) => i.id === fromId);
  const to = ordered.findIndex((i) => i.id === toId);
  if (from < 0 || to < 0) return null;
  return ordered.slice(Math.min(from, to), Math.max(from, to) + 1);
}

export function createSelectionStore(initial: Partial<SelectionState> = {}): SelectionStore {
  return createStore<SelectionState & SelectionActions>()((set) => ({
    ...EMPTY_SCOPE,
    items: [],
    focus: [],
    region: null,
    anchorId: null,
    ...initial,
    select: (item) => set({ items: [item], anchorId: item.id, region: null }),
    toggle: (item) =>
      set((s) => {
        const present = s.items.some((i) => i.id === item.id);
        return {
          items: present ? s.items.filter((i) => i.id !== item.id) : [...s.items, item],
          anchorId: item.id,
          region: null,
        };
      }),
    extend: (item, ordered) =>
      set((s) => {
        const range = s.anchorId ? rangeBetween(ordered, s.anchorId, item.id) : null;
        // Without an anchor in this grid, ⇧ click behaves like a plain click.
        if (!range) return { items: [item], anchorId: item.id, region: null };
        return { items: range, region: null };
      }),
    selectAll: (ordered) =>
      set({ items: [...ordered], anchorId: ordered[0]?.id ?? null, region: null }),
    clear: () => set({ items: [], focus: [], anchorId: null, region: null }),
    unpick: () => set({ items: [], anchorId: null, region: null }),
    setFocus: (items) => set({ focus: [...items] }),
    setRegion: (region) => set({ region }),
    setScope: (patch) =>
      set((s) => {
        const changedUniverse = patch.universeId !== undefined && patch.universeId !== s.universeId;
        return changedUniverse
          ? { ...patch, items: [], focus: [], anchorId: null, region: null }
          : patch;
      }),
  }));
}

/** What Claude is shown: what the person picked, else what the screen shows in large. */
export function contextItems(
  state: Pick<SelectionState, "items" | "focus">,
): readonly SelectedItem[] {
  return state.items.length > 0 ? state.items : state.focus;
}

/**
 * Payload sent with a chat message or an `assist` action (docs/plan.md 17.13), with the
 * capsule references apart from the generation outputs.
 */
export interface ChatSelection extends SelectionScope {
  entityIds: string[];
  outputIds: string[];
  referenceIds: string[];
  region: Region | null;
}

export function toChatSelection(state: SelectionState): ChatSelection {
  const ids = (kind: SelectedKind) => state.items.filter((i) => i.kind === kind).map((i) => i.id);
  return {
    workspace: state.workspace,
    universeId: state.universeId,
    explorationId: state.explorationId,
    episodeId: state.episodeId,
    shotId: state.shotId,
    takeId: state.takeId,
    entityIds: ids("entity"),
    outputIds: ids("output"),
    referenceIds: ids("reference"),
    region: state.region,
  };
}

const WORDS = {
  entity: ["entité", "entités"],
  image: ["image", "images"],
  video: ["vidéo", "vidéos"],
  audio: ["son", "sons"],
  shot: ["plan", "plans"],
  reference: ["référence", "références"],
} as const;

/** "Profil gauche" alone; "2 références", "1 entité, 3 images"; or "aucune sélection". */
export function selectionSummary(
  items: readonly (Pick<SelectedItem, "kind"> & Partial<Pick<SelectedItem, "label" | "media">>)[],
): string {
  if (items.length === 0) return "aucune sélection";
  if (items.length === 1 && items[0]!.label) return items[0]!.label;
  const word = (i: (typeof items)[number]) => (i.kind === "output" ? (i.media ?? "image") : i.kind);
  return (Object.keys(WORDS) as (keyof typeof WORDS)[])
    .map((kind) => {
      const n = items.filter((i) => word(i) === kind).length;
      if (n === 0) return null;
      const [one, many] = WORDS[kind];
      return `${n} ${n === 1 ? one : many}`;
    })
    .filter(Boolean)
    .join(", ");
}
