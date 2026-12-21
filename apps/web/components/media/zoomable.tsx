import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

/** A picture that opens the viewer on click (ST-18): the same gesture everywhere. */
export function Zoomable({
  label,
  onOpen,
  children,
  className,
}: {
  /** What is shown, for « Agrandir … ». */
  label: string;
  onOpen: () => void;
  children: ReactNode;
  className?: string;
}) {
  return (
    <button
      type="button"
      aria-label={`Agrandir ${label}`}
      title="Agrandir"
      data-testid="media-open"
      onClick={onOpen}
      className={cn("block cursor-zoom-in outline-offset-2", className)}
    >
      {children}
    </button>
  );
}
