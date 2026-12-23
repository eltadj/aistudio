/**
 * The studio's one viewer (ST-18): any image or video opens it, wherever it is shown. A
 * component calls `useViewer(items, actions)` with the media around it (the sheet's cells, a
 * capsule's references…) and, when it knows them, the actions that apply to the item shown
 * (keep, reject, add to the references, regenerate, animate). While the viewer is open, the
 * component that opened it keeps its items and actions current, so a decision taken in the
 * viewer shows there at once. `GlobalViewer` (in the frame) draws it.
 */
import { type ReactNode, useCallback, useEffect, useId } from "react";
import { create } from "zustand";
import type { MediaItem } from "./media";

/** What can be done with the item shown; `close` shuts the viewer first when the action
 * takes the person elsewhere. */
export type ViewerActions = (item: MediaItem, close: () => void) => ReactNode;

interface ViewerState {
  items: MediaItem[];
  index: number | null;
  actions: ViewerActions | null;
  /** Opened on the comparison of this item with the one shown. */
  compareWith: string | null;
  /** Opened ready to draw a zone to change (E on a reference, M7-01). */
  zoning: boolean;
  /** The component that opened it, the only one that refreshes it. */
  owner: string | null;
  open: (
    owner: string,
    items: readonly MediaItem[],
    index: number,
    actions?: ViewerActions,
    compareWith?: string | null,
    zoning?: boolean,
  ) => void;
  refresh: (owner: string, items: readonly MediaItem[], actions?: ViewerActions) => void;
  setIndex: (index: number) => void;
  close: () => void;
}

export const useViewerStore = create<ViewerState>()((set, get) => ({
  items: [],
  index: null,
  actions: null,
  compareWith: null,
  zoning: false,
  owner: null,
  open: (owner, items, index, actions, compareWith, zoning) => {
    if (items.length === 0) return;
    set({
      owner,
      items: [...items],
      index: Math.max(0, Math.min(index, items.length - 1)),
      actions: actions ?? null,
      compareWith: compareWith ?? null,
      zoning: zoning ?? false,
    });
  },
  refresh: (owner, items, actions) => {
    const state = get();
    if (state.owner !== owner || state.index === null) return;
    if (items.length === 0) return set({ index: null, owner: null });
    // The item shown stays shown when the list moves around it.
    const shown = state.items[state.index]?.id;
    const at = items.findIndex((i) => i.id === shown);
    set({
      items: [...items],
      index: at >= 0 ? at : Math.min(state.index, items.length - 1),
      actions: actions ?? null,
    });
  },
  setIndex: (index) => set({ index }),
  close: () => set({ index: null, owner: null }),
}));

/** Returns `open(index, compareWith?, zoning?)`: the viewer on `items[index]`, beside the item
 * `compareWith` when given, ready to draw a zone with `zoning`, kept current while open. */
export function useViewer(items: readonly MediaItem[], actions?: ViewerActions) {
  const owner = useId();
  const open = useViewerStore((s) => s.open);
  useEffect(() => {
    useViewerStore.getState().refresh(owner, items, actions);
  });
  useEffect(
    () => () => {
      if (useViewerStore.getState().owner === owner) useViewerStore.getState().close();
    },
    [owner],
  );
  return useCallback(
    (index: number, compareWith?: string, zoning?: boolean) =>
      open(owner, items, index, actions, compareWith, zoning),
    [open, owner, items, actions],
  );
}

/** The name a download is saved under is set by the server (kind and hash). */
export function downloadUrl(assetId: string): string {
  return `/api/v1/assets/${assetId}/content?download=true`;
}
