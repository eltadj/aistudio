import { Check, Hash, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

/** Descriptive tag (docs/plan.md 17.4): grey chip "# écharpe rouge", removable when editable. */
export function TagChip({
  label,
  onRemove,
  className,
}: {
  label: string;
  onRemove?: () => void;
  className?: string;
}) {
  return (
    <span
      data-slot="tag-chip"
      className={cn(
        "inline-flex h-6 items-center gap-1 rounded-chip border border-line bg-overlay pr-1 pl-1.5 text-xs text-ink",
        !onRemove && "pr-2",
        className,
      )}
    >
      <Hash aria-hidden="true" className="size-3 text-ink-muted" />
      {label}
      {onRemove && (
        <Button
          variant="ghost"
          size="icon-xs"
          aria-label={`Retirer le tag ${label}`}
          onClick={onRemove}
        >
          <X aria-hidden="true" />
        </Button>
      )}
    </span>
  );
}

/**
 * Tag suggested by Claude (docs/plan.md 17.4): violet and dashed, like everything Claude
 * proposes, until a person accepts (✓) or refuses (✗) it.
 */
export function SuggestedTagChip({
  label,
  onAccept,
  onReject,
  className,
}: {
  label: string;
  onAccept: () => void;
  onReject: () => void;
  className?: string;
}) {
  return (
    <span
      data-slot="suggested-tag-chip"
      className={cn(
        "inline-flex h-6 items-center gap-1 rounded-chip border border-dashed border-claude bg-claude-soft pr-0.5 pl-1.5 text-xs text-claude-ink",
        className,
      )}
    >
      <Hash aria-hidden="true" className="size-3" />
      {label}
      <span className="sr-only"> (suggéré par Claude)</span>
      <Button
        variant="ghost"
        size="icon-xs"
        className="text-claude-ink hover:bg-claude/30 hover:text-white"
        aria-label={`Accepter le tag ${label}`}
        onClick={onAccept}
      >
        <Check aria-hidden="true" />
      </Button>
      <Button
        variant="ghost"
        size="icon-xs"
        className="text-claude-ink hover:bg-claude/30 hover:text-white"
        aria-label={`Refuser le tag ${label}`}
        onClick={onReject}
      >
        <X aria-hidden="true" />
      </Button>
    </span>
  );
}
