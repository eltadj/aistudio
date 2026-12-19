"use client";

import { ChevronDown, Hash, Search, Square, SquareCheck, X } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { LifecycleBadge } from "@/components/studio/lifecycle-badge";
import { TagChip } from "@/components/studio/tag-chip";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { KIND_LABELS } from "@/lib/canon";
import {
  type LibraryFacets,
  type LibraryFilters,
  DEFAULT_FILTERS,
  isFiltered,
  kindTabs,
  toggle,
} from "@/lib/library";
import { LIFECYCLES } from "@/lib/lifecycle";
import { cn } from "@/lib/utils";

/** Delay before a typed search updates the URL and the query. */
const SEARCH_DELAY_MS = 250;

function Count({ n }: { n: number | undefined }) {
  return <span className="text-xs text-ink-muted tabular-nums">{n ?? 0}</span>;
}

function Toggle({
  pressed,
  onClick,
  children,
  className,
  ...rest
}: {
  pressed: boolean;
  onClick: () => void;
  children: ReactNode;
  className?: string;
  "data-testid"?: string;
  "data-value"?: string;
}) {
  return (
    <button
      type="button"
      aria-pressed={pressed}
      onClick={onClick}
      className={cn(
        "inline-flex h-8 items-center gap-1.5 rounded-chip border px-2.5 text-sm transition-colors",
        pressed
          ? "border-line-strong bg-overlay text-ink"
          : "border-transparent text-ink-muted hover:bg-raised hover:text-ink",
        className,
      )}
      {...rest}
    >
      {children}
    </button>
  );
}

/** The search box: typed text reaches `onSearch` after a short pause. */
function SearchBox({ value, onSearch }: { value: string; onSearch: (q: string) => void }) {
  const [text, setText] = useState(value);
  // The URL wins when it changes from elsewhere (filters cleared, back button).
  const [shown, setShown] = useState(value);
  if (value !== shown) {
    setShown(value);
    setText(value);
  }
  useEffect(() => {
    if (text === value) return;
    const timer = setTimeout(() => onSearch(text), SEARCH_DELAY_MS);
    return () => clearTimeout(timer);
  }, [text, value, onSearch]);

  return (
    <label className="relative block w-64">
      <span className="sr-only">Rechercher une entité</span>
      <Search
        aria-hidden="true"
        className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-ink-muted"
      />
      <input
        type="search"
        placeholder="Nom, résumé, tag…"
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter") onSearch(text);
        }}
        className="h-9 w-full rounded-chip border border-line bg-raised pr-3 pl-8 text-sm placeholder:text-ink-faint"
      />
    </label>
  );
}

/**
 * Library filters (docs/plan.md 17.5, S8): kind tabs with their counts, search, lifecycle
 * toggles, tags. Counts are the facets of the current answer: what each value would leave.
 */
export function LibraryFilterBar({
  filters,
  facets,
  onChange,
}: {
  filters: LibraryFilters;
  facets: LibraryFacets | undefined;
  onChange: (filters: LibraryFilters) => void;
}) {
  const all = Object.values(facets?.kinds ?? {}).reduce((a, b) => a + b, 0);
  const tagCounts = new Map((facets?.tags ?? []).map((t) => [t.tag, t.count]));
  // A chosen tag stays offered even when nothing else carries it any more.
  const offered = [
    ...(facets?.tags ?? []).map((t) => t.tag),
    ...filters.tags.filter((t) => !tagCounts.has(t)),
  ];
  const set = (patch: Partial<LibraryFilters>) => onChange({ ...filters, ...patch });

  return (
    <div className="space-y-3" data-testid="library-filters">
      <div className="flex flex-wrap items-center gap-3">
        <div role="group" aria-label="Type d'entité" className="flex flex-wrap items-center gap-1">
          <Toggle
            pressed={filters.kind === null}
            onClick={() => set({ kind: null })}
            data-testid="kind-filter"
            data-value="all"
          >
            Tout <Count n={all} />
          </Toggle>
          {kindTabs(facets).map(({ kind, count }) => (
            <Toggle
              key={kind}
              pressed={filters.kind === kind}
              onClick={() => set({ kind })}
              data-testid="kind-filter"
              data-value={kind}
            >
              {KIND_LABELS[kind] ?? kind} <Count n={count} />
            </Toggle>
          ))}
        </div>
        <span className="flex-1" />
        <SearchBox value={filters.q} onSearch={(q) => set({ q })} />
      </div>

      <div className="flex flex-wrap items-center gap-3 text-sm">
        <div
          role="group"
          aria-label="Cycle de vie"
          className="flex flex-wrap items-center gap-1"
          data-testid="lifecycle-filters"
        >
          {LIFECYCLES.map((lifecycle) => (
            <Toggle
              key={lifecycle}
              pressed={filters.lifecycles.includes(lifecycle)}
              onClick={() => set({ lifecycles: toggle(filters.lifecycles, lifecycle) })}
              className="px-1.5"
              data-testid="lifecycle-filter"
              data-value={lifecycle}
            >
              {filters.lifecycles.includes(lifecycle) ? (
                <SquareCheck aria-hidden="true" className="size-4 text-ink" />
              ) : (
                <Square aria-hidden="true" className="size-4 text-ink-muted" />
              )}
              <LifecycleBadge lifecycle={lifecycle} />
              <Count n={facets?.lifecycles[lifecycle]} />
            </Toggle>
          ))}
        </div>

        <Popover>
          <PopoverTrigger asChild>
            <Button variant="outline" size="sm" data-testid="tag-filter-trigger">
              <Hash aria-hidden="true" />
              Tags
              {filters.tags.length > 0 && (
                <span className="rounded-full bg-ink px-1.5 text-canvas tabular-nums">
                  {filters.tags.length}
                </span>
              )}
              <ChevronDown aria-hidden="true" />
            </Button>
          </PopoverTrigger>
          <PopoverContent align="start" className="w-64 p-1.5">
            {offered.length === 0 ? (
              <p className="p-2 text-ink-muted">
                Aucun tag : ils viennent des références approuvées.
              </p>
            ) : (
              <div role="group" aria-label="Tags" className="max-h-72 overflow-y-auto">
                {offered.map((tag) => (
                  <button
                    key={tag}
                    type="button"
                    aria-pressed={filters.tags.includes(tag)}
                    onClick={() => set({ tags: toggle(filters.tags, tag) })}
                    data-testid="tag-option"
                    className={cn(
                      "flex w-full items-center gap-2 rounded-chip px-2 py-1.5 text-left hover:bg-overlay",
                      filters.tags.includes(tag) && "bg-overlay",
                    )}
                  >
                    <Hash aria-hidden="true" className="size-3.5 text-ink-muted" />
                    <span className="min-w-0 flex-1 truncate">{tag}</span>
                    <Count n={tagCounts.get(tag)} />
                  </button>
                ))}
              </div>
            )}
          </PopoverContent>
        </Popover>

        {filters.tags.map((tag) => (
          <TagChip
            key={tag}
            label={tag}
            onRemove={() => set({ tags: filters.tags.filter((t) => t !== tag) })}
          />
        ))}

        {isFiltered(filters) && (
          <Button
            variant="ghost"
            size="sm"
            onClick={() => onChange({ ...DEFAULT_FILTERS, kind: filters.kind })}
          >
            <X aria-hidden="true" />
            Effacer les filtres
          </Button>
        )}
      </div>
    </div>
  );
}
