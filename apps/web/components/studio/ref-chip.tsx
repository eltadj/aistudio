import { Clock, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  REF_ROLE_LABELS,
  type RefRole,
  type RefScope,
  type RefSource,
  TEMPORARY_LABELS,
  refLook,
} from "@/lib/refs";
import { cn } from "@/lib/utils";
import { Thumb } from "./thumb";

/**
 * A reference on a generation's tray (docs/plan.md 17.4). Automatic references (planner,
 * Claude) have the violet edge and "auto"; manual ones say "manuel" in white. Temporary
 * references (this generation only, or pinned on the exploration) are hatched with a clock.
 */
export function RefChip({
  assetId,
  label,
  role,
  source,
  scope,
  thumbnailUrl,
  reason,
  onRemove,
  roleLabel = REF_ROLE_LABELS[role],
  className,
}: {
  assetId: string;
  label: string;
  role: RefRole;
  source: RefSource;
  scope: RefScope;
  thumbnailUrl?: string | null;
  /** Why the planner chose it; shown as the tooltip. */
  reason?: string;
  onRemove?: () => void;
  /** What it is here, when its role alone does not say it (the first image of a video). */
  roleLabel?: string;
  className?: string;
}) {
  const look = refLook(source, scope);
  const chip = (
    <span
      data-slot="ref-chip"
      data-asset-id={assetId}
      data-origin={look.origin}
      data-temporary={look.temporary ?? undefined}
      title={reason}
      className={cn(
        "inline-flex h-8 shrink-0 items-center gap-1.5 rounded-chip whitespace-nowrap border border-line bg-raised py-1 pr-1 pl-1 text-xs text-ink",
        look.origin === "auto" && "border-l-2 border-l-claude",
        !onRemove && "pr-2",
        !look.temporary && className,
      )}
    >
      <Thumb
        src={thumbnailUrl}
        alt=""
        seed={assetId}
        label={label.charAt(0).toUpperCase()}
        className="size-6 text-[0.625rem]"
      />
      <span className="flex min-w-0 flex-col leading-tight">
        <span className="max-w-32 truncate font-medium">{label}</span>
        <span className="text-[0.6875rem] text-ink-muted">{roleLabel}</span>
      </span>
      {look.temporary && (
        <span className="inline-flex items-center gap-0.5 text-[0.6875rem] text-ink-muted">
          <Clock aria-hidden="true" className="size-3" />
          {TEMPORARY_LABELS[look.temporary]}
        </span>
      )}
      <span
        className={cn(
          "rounded px-1 text-[0.6875rem] leading-4",
          look.origin === "auto" ? "bg-claude-soft text-claude-ink" : "bg-overlay text-white",
        )}
      >
        {look.origin === "auto" ? "auto" : "manuel"}
      </span>
      {onRemove && (
        <Button
          variant="ghost"
          size="icon-xs"
          aria-label={`Retirer la référence ${label}`}
          onClick={onRemove}
        >
          <X aria-hidden="true" />
        </Button>
      )}
    </span>
  );
  if (!look.temporary) return chip;
  return (
    <span className={cn("hatched inline-flex shrink-0 rounded-[0.5rem] p-[2px]", className)}>
      {chip}
    </span>
  );
}
