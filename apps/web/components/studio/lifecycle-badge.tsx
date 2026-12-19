import { Archive, Check, Hourglass, Pencil, Stamp, type LucideIcon } from "lucide-react";
import { type Lifecycle, lifecycleName } from "@/lib/lifecycle";
import { cn } from "@/lib/utils";

const LOOK: Record<Lifecycle, { icon: LucideIcon; className: string }> = {
  draft: { icon: Pencil, className: "border-dashed border-draft/70 bg-draft-soft text-draft" },
  candidate: { icon: Hourglass, className: "border-candidate/40 bg-candidate-soft text-candidate" },
  approved: { icon: Check, className: "border-approved/40 bg-approved-soft text-approved" },
  canonical: { icon: Stamp, className: "border-canonical/40 bg-canonical-soft text-canonical" },
  archived: { icon: Archive, className: "border-line bg-archived-soft text-archived" },
};

/**
 * Lifecycle badge (docs/plan.md 17.4). `mini` keeps only the icon, for mentions and thumbnails;
 * its accessible name still says the state.
 */
export function LifecycleBadge({
  lifecycle,
  capsuleVersion,
  size = "default",
  className,
}: {
  lifecycle: Lifecycle;
  /** Shown only when canonical ("Canon v2"). */
  capsuleVersion?: number | null;
  size?: "default" | "mini";
  className?: string;
}) {
  const { icon: Icon, className: look } = LOOK[lifecycle];
  const name = lifecycleName(lifecycle, capsuleVersion);
  if (size === "mini") {
    return (
      <span
        role="img"
        aria-label={name}
        title={name}
        data-slot="lifecycle-badge"
        data-lifecycle={lifecycle}
        className={cn(
          "inline-flex size-4 shrink-0 items-center justify-center rounded-full border",
          look,
          className,
        )}
      >
        <Icon aria-hidden="true" className="size-2.5" strokeWidth={2.5} />
      </span>
    );
  }
  return (
    <span
      data-slot="lifecycle-badge"
      data-lifecycle={lifecycle}
      className={cn(
        "inline-flex h-5 shrink-0 items-center gap-1 rounded-chip border px-1.5 text-xs leading-none font-medium",
        look,
        className,
      )}
    >
      <Icon aria-hidden="true" className="size-3" strokeWidth={2.25} />
      {name}
    </span>
  );
}
