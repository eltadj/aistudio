"use client";

import { useVirtualizer } from "@tanstack/react-virtual";
import {
  type KeyboardEvent,
  type ReactNode,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { useSelectableGrid } from "@/components/selection-provider";
import { SELECTED_OUTLINE, SelectedMark } from "@/components/studio/selected-mark";
import { type MediaItem, galleryColumns } from "@/lib/media";
import { type SelectedItem, type SelectedKind, mediaSelection } from "@/lib/selection";
import { cn } from "@/lib/utils";
import { MediaCard } from "./media-card";
import { Viewer } from "./viewer";

const GAP = 12;
const CAPTION = 28;
/** Room around the cells for the outline of a selected one, which the scroller would cut. */
const EDGE = 4;

/**
 * A virtualised grid of media (docs/plan.md 17.13): only the visible rows are in the DOM, the
 * next page is asked for near the end (cursor pagination), items are selectable as Claude's
 * context, and `Espace` or a double click opens the viewer.
 */
export function Gallery({
  items,
  label,
  kind,
  hasMore = false,
  loadingMore = false,
  onLoadMore,
  minCell = 168,
  cellRatio = 3 / 4,
  overlay,
  caption,
  onOpen,
  status,
  className,
}: {
  items: readonly MediaItem[];
  /** Name of the listbox. */
  label: string;
  /** What a selected item is for Claude. */
  kind: SelectedKind;
  hasMore?: boolean;
  loadingMore?: boolean;
  onLoadMore?: () => void;
  /** Smallest cell width, in px. */
  minCell?: number;
  /** Width / height of a cell's media area. */
  cellRatio?: number;
  overlay?: (item: MediaItem) => ReactNode;
  caption?: (item: MediaItem) => ReactNode;
  /** Opens an item elsewhere (the studio's viewer, with its actions) than in the grid's own. */
  onOpen?: (index: number) => void;
  /** Said under the grid in place of the count of what is loaded. */
  status?: ReactNode;
  className?: string;
}) {
  const scroller = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const [viewing, setViewing] = useState<number | null>(null);
  // The item to give the focus back to once the viewer has closed.
  const lastViewed = useRef(0);
  useEffect(() => {
    if (viewing !== null) lastViewed.current = viewing;
  }, [viewing]);

  useLayoutEffect(() => {
    const node = scroller.current;
    if (!node) return;
    setWidth(node.clientWidth - 2 * EDGE);
    const observer = new ResizeObserver(() => setWidth(node.clientWidth - 2 * EDGE));
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  const columns = galleryColumns(width, minCell, GAP);
  const cellWidth = width > 0 ? Math.floor((width - GAP * (columns - 1)) / columns) : minCell;
  const mediaHeight = Math.round(cellWidth / cellRatio);
  const rowHeight = mediaHeight + CAPTION + GAP;
  const rowCount = Math.ceil(items.length / columns);

  // The virtualiser's functions change on every scroll; this component is not memoised by the
  // React Compiler, so they are read fresh on each render.
  // eslint-disable-next-line react-hooks/incompatible-library
  const virtualizer = useVirtualizer({
    count: rowCount,
    getScrollElement: () => scroller.current,
    estimateSize: () => rowHeight,
    overscan: 2,
  });
  useEffect(() => virtualizer.measure(), [virtualizer, rowHeight]);
  const rows = virtualizer.getVirtualItems();
  const firstRow = rows[0]?.index ?? 0;
  const lastRow = rows.at(-1)?.index ?? 0;

  // Near the end of what is loaded, ask for the next page.
  useEffect(() => {
    if (hasMore && !loadingMore && lastRow >= rowCount - 3) onLoadMore?.();
  }, [hasMore, loadingMore, lastRow, rowCount, onLoadMore]);

  const choices = useMemo<SelectedItem[]>(
    () => items.map((item) => mediaSelection(kind, item)),
    [items, kind],
  );
  const scrollToIndex = useCallback(
    (index: number) => virtualizer.scrollToIndex(Math.floor(index / columns), { align: "auto" }),
    [virtualizer, columns],
  );
  const { listProps, itemProps, isSelected, focused, focusIndex } = useSelectableGrid(choices, {
    columns,
    scrollToIndex,
    rendered: { first: firstRow * columns, last: (lastRow + 1) * columns - 1 },
  });

  const show = onOpen ?? setViewing;
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === " " && items[focused]) {
      event.preventDefault();
      show(focused);
      return;
    }
    listProps.onKeyDown(event);
  };

  return (
    <div className="space-y-2">
      <div
        ref={scroller}
        {...listProps}
        onKeyDown={onKeyDown}
        aria-label={label}
        data-testid="gallery"
        data-columns={columns}
        className={cn("relative -mx-1 -mt-1 mb-2 h-[70vh] overflow-y-auto p-1", className)}
      >
        <div style={{ height: virtualizer.getTotalSize(), position: "relative" }}>
          {rows.map((row) => (
            <div
              key={row.key}
              style={{
                position: "absolute",
                top: 0,
                left: 0,
                width: "100%",
                height: rowHeight,
                transform: `translateY(${row.start}px)`,
                gap: GAP,
              }}
              className="flex"
            >
              {items.slice(row.index * columns, (row.index + 1) * columns).map((item, column) => {
                const index = row.index * columns + column;
                const selected = isSelected(item.id);
                return (
                  <div
                    key={item.id}
                    {...itemProps(choices[index]!, index)}
                    aria-posinset={index + 1}
                    aria-setsize={hasMore ? -1 : items.length}
                    data-testid="gallery-item"
                    data-index={index}
                    onDoubleClick={() => show(index)}
                    style={{ width: cellWidth }}
                    className={cn(
                      "h-fit cursor-pointer rounded-chip select-none",
                      selected && SELECTED_OUTLINE,
                    )}
                  >
                    <MediaCard
                      item={item}
                      width={cellWidth}
                      height={mediaHeight}
                      overlay={
                        <>
                          {overlay?.(item)}
                          {selected && <SelectedMark />}
                        </>
                      }
                    />
                    <div
                      className="truncate px-1 text-xs leading-7 text-ink-muted"
                      style={{ height: CAPTION }}
                    >
                      {caption ? caption(item) : item.label}
                    </div>
                  </div>
                );
              })}
            </div>
          ))}
        </div>
      </div>
      <p role="status" className="text-xs text-ink-muted" data-testid="gallery-status">
        {loadingMore
          ? "Chargement de la suite…"
          : (status ??
            `${items.length}${hasMore ? "+" : ""} élément${items.length > 1 ? "s" : ""} · Espace ou double clic pour agrandir`)}
      </p>
      <Viewer
        items={items}
        index={viewing}
        onIndexChange={setViewing}
        onClose={() => setViewing(null)}
        hasMore={hasMore}
        onLoadMore={onLoadMore}
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          focusIndex(lastViewed.current);
        }}
      />
    </div>
  );
}
