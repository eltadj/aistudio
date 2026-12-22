"use client";

import {
  createContext,
  type KeyboardEvent,
  type MouseEvent,
  type ReactNode,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
} from "react";
import { useStore } from "zustand";
import {
  type SelectedItem,
  type SelectionActions,
  type SelectionState,
  type SelectionStore,
  clickIntent,
  createSelectionStore,
} from "@/lib/selection";

const SelectionContext = createContext<SelectionStore | null>(null);

/**
 * One selection store per browser tab (docs/plan.md 17.13). Created in a provider rather than
 * at module level, so a server render never shares a store between requests.
 */
export function SelectionProvider({
  initial,
  children,
}: {
  initial?: Partial<SelectionState>;
  children: ReactNode;
}) {
  const [store] = useState(() => createSelectionStore(initial));
  return <SelectionContext.Provider value={store}>{children}</SelectionContext.Provider>;
}

export function useSelectionStore(): SelectionStore {
  const store = useContext(SelectionContext);
  if (!store) throw new Error("useSelection outside SelectionProvider");
  return store;
}

export function useSelection<U>(selector: (state: SelectionState & SelectionActions) => U): U {
  return useStore(useSelectionStore(), selector);
}

/**
 * What the screen shows in large, as Claude's context while nothing is picked (ST-22); null
 * leaves the context to another part of the screen.
 */
export function useScreenContext(items: readonly SelectedItem[] | null): void {
  const store = useContext(SelectionContext); // none in the /dev/ui gallery's loose demos
  const shown = items?.map((i) => `${i.kind}:${i.id}`).join(" ") ?? null;
  const latest = useRef(items);
  useEffect(() => {
    latest.current = items;
  });
  useEffect(() => {
    if (shown === null || !store) return;
    store.getState().setFocus(latest.current ?? []);
    return () => store.getState().setFocus([]);
  }, [shown, store]);
}

/** Options of a grid whose items are not all in the DOM (virtualised). */
export interface GridOptions {
  /** Items per row: ↑ and ↓ move by a row. 1 for a list or a wrapping strip. */
  columns?: number;
  /** Brings an item into the DOM before the focus moves to it. */
  scrollToIndex?: (index: number) => void;
  /** Indexes in the DOM; the tabbable item falls back to the first of them. */
  rendered?: { first: number; last: number };
}

/**
 * Multi-selection in a grid, as a listbox: click selects, ⌘/Ctrl click adds or removes,
 * ⇧ click selects the range from the last click. From the keyboard, the arrows move,
 * ⇧ + arrow extends, `Entrée` adds or removes, ⌘/Ctrl + A selects all, `Échap` empties
 * (global shortcut); `Espace` stays free for the viewer (docs/plan.md 17.11).
 */
export function useSelectableGrid(items: readonly SelectedItem[], options: GridOptions = {}) {
  const { columns = 1, scrollToIndex, rendered } = options;
  const store = useSelectionStore();
  const selected = useStore(store, (s) => s.items);
  const [focused, setFocused] = useState(0);
  const nodes = useRef(new Map<number, HTMLElement>());

  const isSelected = useCallback((id: string) => selected.some((i) => i.id === id), [selected]);

  const current = Math.max(0, Math.min(focused, items.length - 1));
  const tabbable =
    rendered && (current < rendered.first || current > rendered.last) ? rendered.first : current;

  /** Moves the focus to an item, scrolling it into the DOM first if needed. */
  const focusIndex = useCallback(
    (index: number) => {
      const target = Math.max(0, Math.min(items.length - 1, index));
      setFocused(target);
      scrollToIndex?.(target);
      const focus = (tries: number) => {
        const node = nodes.current.get(target);
        if (node) node.focus();
        else if (tries > 0) requestAnimationFrame(() => focus(tries - 1));
      };
      focus(3);
      return target;
    },
    [items.length, scrollToIndex],
  );

  const moveTo = (index: number, extend: boolean) => {
    const target = focusIndex(index);
    const item = items[target];
    if (!extend || !item) return;
    // ⇧ + arrow from an item never clicked: the range starts where the focus was.
    if (!store.getState().anchorId && items[current]) {
      store.setState({ anchorId: items[current].id });
    }
    store.getState().extend(item, items);
  };

  const onListKeyDown = (event: KeyboardEvent<HTMLElement>) => {
    const row = columns > 1 ? columns : 1;
    if (event.key === "ArrowRight") moveTo(current + 1, event.shiftKey);
    else if (event.key === "ArrowLeft") moveTo(current - 1, event.shiftKey);
    else if (event.key === "ArrowDown") moveTo(current + row, event.shiftKey);
    else if (event.key === "ArrowUp") moveTo(current - row, event.shiftKey);
    else if (event.key === "Home") moveTo(0, event.shiftKey);
    else if (event.key === "End") moveTo(items.length - 1, event.shiftKey);
    else if (event.key === "Enter" && items[current]) store.getState().toggle(items[current]);
    else if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "a") {
      store.getState().selectAll(items);
    } else return;
    event.preventDefault();
  };

  const listProps = {
    role: "listbox" as const,
    "aria-multiselectable": true,
    onKeyDown: onListKeyDown,
  };

  const itemProps = (item: SelectedItem, index: number) => ({
    role: "option" as const,
    "aria-selected": isSelected(item.id),
    "data-selected": isSelected(item.id),
    tabIndex: index === tabbable ? 0 : -1,
    ref: (node: HTMLElement | null) => {
      if (node) nodes.current.set(index, node);
      else nodes.current.delete(index);
    },
    onFocus: () => setFocused(index),
    onClick: (event: MouseEvent<HTMLElement>) => {
      const actions = store.getState();
      const intent = clickIntent(event);
      if (intent === "extend") actions.extend(item, items);
      else if (intent === "toggle") actions.toggle(item);
      else actions.select(item);
    },
  });

  return { listProps, itemProps, isSelected, focused: current, focusIndex };
}
