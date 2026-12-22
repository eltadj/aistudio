import { Play } from "lucide-react";
import { formatDuration } from "@/lib/media";

/** Over the still of a clip: it moves, and for how long. Its place is `relative`. */
export function ClipMark({ durationMs }: { durationMs?: number | null }) {
  return (
    <span
      data-testid="clip-mark"
      className="pointer-events-none absolute bottom-1 left-1 inline-flex items-center gap-1 rounded-chip bg-canvas/80 px-1.5 py-0.5 text-[11px] text-ink tabular-nums"
    >
      <Play aria-hidden="true" className="size-3" />
      {formatDuration(durationMs ?? null)}
    </span>
  );
}
