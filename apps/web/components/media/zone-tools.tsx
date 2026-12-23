import { BoxSelect, Eraser, Lasso } from "lucide-react";
import { Button } from "@/components/ui/button";
import { formatDuration } from "@/lib/media";
import type { Zone, ZoneShape } from "@/lib/zone";

const SHAPES: { value: ZoneShape; label: string; Icon: typeof Lasso }[] = [
  { value: "rect", label: "Rectangle", Icon: BoxSelect },
  { value: "lasso", label: "Lasso", Icon: Lasso },
];

/** How the zone is drawn on the picture, and how it is erased. */
export function ZoneShapes({ zone, onZone }: { zone: Zone; onZone: (zone: Zone) => void }) {
  return (
    <div className="flex items-center gap-1" role="group" aria-label="Forme de la zone">
      {SHAPES.map(({ value, label, Icon }) => (
        <button
          key={value}
          type="button"
          aria-pressed={zone.shape === value}
          onClick={() => onZone({ ...zone, shape: value, points: [] })}
          className="flex h-8 items-center gap-1.5 rounded-chip border border-line px-2 text-xs text-ink-muted aria-pressed:border-ink aria-pressed:bg-raised aria-pressed:text-ink [&_svg]:size-4"
        >
          <Icon aria-hidden="true" />
          {label}
        </button>
      ))}
      <Button
        variant="ghost"
        size="sm"
        className="ml-auto"
        disabled={zone.points.length === 0}
        onClick={() => onZone({ ...zone, points: [] })}
      >
        <Eraser aria-hidden="true" />
        Effacer
      </Button>
    </div>
  );
}

/** The part of the video it is about: `whole` says what it is without one. */
export function ZoneRange({
  zone,
  onZone,
  whole,
  clear,
}: {
  zone: Zone;
  onZone: (zone: Zone) => void;
  whole: string;
  clear: string;
}) {
  return (
    <p className="flex items-center justify-between gap-2 text-xs" data-testid="zone-range">
      {zone.range ? (
        <>
          <span className="tabular-nums">
            De {formatDuration(zone.range.startMs)} à {formatDuration(zone.range.endMs)}
          </span>
          <Button variant="ghost" size="sm" onClick={() => onZone({ ...zone, range: null })}>
            {clear}
          </Button>
        </>
      ) : (
        <span className="text-ink-muted">{whole}</span>
      )}
    </p>
  );
}
