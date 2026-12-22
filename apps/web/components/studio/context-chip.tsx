import { X } from "lucide-react";
import { type SelectedItem, selectionSummary } from "@/lib/selection";
import { cn } from "@/lib/utils";
import { Thumb } from "./thumb";

/** Thumbnails shown before "+N". */
export const CONTEXT_THUMBS = 4;

/**
 * Claude's context (docs/plan.md 17.3): the selection, else the image on screen, as thumbnails at their real ratio and
 * a summary, with a button that empties it. Entities without a picture show their initials.
 */
export function ContextChip({
  items,
  subject,
  onClear,
  className,
}: {
  items: readonly SelectedItem[];
  /** What the exploration is about: Claude knows it whatever is on screen. */
  subject?: string;
  onClear?: () => void;
  className?: string;
}) {
  const summary = selectionSummary(items);
  if (items.length === 0) {
    return (
      <div
        data-testid="claude-context"
        data-count={0}
        className={cn("text-xs text-ink-muted", className)}
      >
        Contexte : {subject ?? summary}
      </div>
    );
  }
  const shown = items.slice(0, CONTEXT_THUMBS);
  const more = items.length - shown.length;
  return (
    <div
      data-testid="claude-context"
      data-count={items.length}
      className={cn(
        "flex items-center gap-2 rounded-chip border border-claude/40 bg-claude-soft py-1 pr-1 pl-2 text-xs text-ink",
        className,
      )}
    >
      <ul aria-label={`Contexte : ${summary}`} className="flex min-w-0 items-center gap-1">
        {shown.map((item) => (
          <li key={item.id} data-testid="context-thumb" data-id={item.id} title={item.label}>
            <Thumb
              src={item.thumbUrl}
              alt={item.label}
              seed={item.id}
              ratio={item.ratio ? String(item.ratio) : "1 / 1"}
              rounded={item.kind === "entity" ? "rounded-full" : "rounded-chip"}
              className="h-8 w-auto max-w-14"
            />
          </li>
        ))}
        {more > 0 && (
          <li className="px-1 text-ink-muted tabular-nums" aria-label={`et ${more} de plus`}>
            +{more}
          </li>
        )}
      </ul>
      <span aria-hidden="true" className="min-w-0 flex-1 truncate text-claude-ink">
        {subject && subject !== summary ? `${subject} · ${summary}` : summary}
      </span>
      {onClear && (
        <button
          type="button"
          onClick={onClear}
          aria-label="Vider la sélection"
          aria-keyshortcuts="Escape"
          className="flex size-6 shrink-0 items-center justify-center rounded-chip text-ink-muted hover:bg-raised hover:text-ink"
        >
          <X aria-hidden="true" className="size-3.5" />
        </button>
      )}
    </div>
  );
}
