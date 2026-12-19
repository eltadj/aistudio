import { Check } from "lucide-react";
import { cn } from "@/lib/utils";

/** Outline of a selected card in a grid (neutral: violet stays Claude's accent). */
export const SELECTED_OUTLINE = "outline-2 outline-offset-2 outline-ink";

/** Check in the corner of a selected card; the option's `aria-selected` says it to readers. */
export function SelectedMark({ className }: { className?: string }) {
  return (
    <span
      aria-hidden="true"
      data-testid="selected-mark"
      className={cn(
        "absolute right-1 bottom-1 flex size-5 items-center justify-center rounded-full bg-ink text-canvas shadow",
        className,
      )}
    >
      <Check className="size-3.5" strokeWidth={3} />
    </span>
  );
}
