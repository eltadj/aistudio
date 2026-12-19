"use client";

import {
  createContext,
  type KeyboardEvent,
  type MouseEvent,
  type ReactNode,
  useCallback,
  useContext,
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

/** Keys of a selectable grid; `Espace` stays free for the viewer (docs/plan.md 17.11). */
const NEXT = new Set(["ArrowRight", "ArrowDown"]);
const PREVIOUS = new Set(["ArrowLeft", "ArrowUp"]);

/**
 * Multi-selection in a grid, as a listbox: click selects, ⌘/Ctrl click adds or removes,
 * ⇧ click selects the range from the last click. From the keyboard, the arrows move,
 * ⇧ + arrow extends, `Entrée` adds or removes, ⌘/Ctrl + A selects all, `Échap` empties
 * (global shortcut).
 */
export function useSelectableGrid(items: readonly SelectedItem[]) {
  const store = useSelectionStore();
  const selected = useStore(store, (s) => s.items);
  const [focused, setFocused] = useState(0);
  const nodes = useRef<(HTMLElement | null)[]>([]);

  const isSelected = useCallback((id: string) => selected.some((i) => i.id === id), [selected]);

  const moveTo = (from: number, index: number, extend: boolean) => {
    const target = Math.max(0, Math.min(items.length - 1, index));
    setFocused(target);
    nodes.current[target]?.focus();
    const item = items[target];
    if (!extend || !item) return;
    // ⇧ + arrow from an item never clicked: the range starts where the focus was.
    if (!store.getState().anchorId && items[from]) store.setState({ anchorId: items[from].id });
    store.getState().extend(item, items);
  };

  const onListKeyDown = (event: KeyboardEvent<HTMLElement>) => {
    const current = Math.min(focused, items.length - 1);
    if (NEXT.has(event.key)) moveTo(current, current + 1, event.shiftKey);
    else if (PREVIOUS.has(event.key)) moveTo(current, current - 1, event.shiftKey);
    else if (event.key === "Home") moveTo(current, 0, event.shiftKey);
    else if (event.key === "End") moveTo(current, items.length - 1, event.shiftKey);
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
    tabIndex: index === Math.min(focused, items.length - 1) ? 0 : -1,
    ref: (node: HTMLElement | null) => {
      nodes.current[index] = node;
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

  return { listProps, itemProps, isSelected };
}
