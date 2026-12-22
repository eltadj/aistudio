"use client";

/** Story-time cursor: the episode at whose end the world is shown. Ticks mark the episodes
 *  where the entity changed. */
export function WorldTimeScrubber({
  range,
  stops,
  value,
  onChange,
}: {
  range: [number, number];
  stops: number[];
  value: number;
  onChange: (episode: number) => void;
}) {
  const [min, max] = range;
  return (
    <div className="rounded-card border border-line bg-panel p-4">
      <div className="flex items-center gap-4">
        <label htmlFor="story-time" className="text-sm font-medium">
          Épisode
        </label>
        <input
          id="story-time"
          type="range"
          min={min}
          max={max}
          step={1}
          value={value}
          list="story-time-stops"
          aria-valuetext={`fin de l'épisode ${value}`}
          onChange={(e) => onChange(Number(e.target.value))}
          className="flex-1 accent-ink"
        />
        <output
          htmlFor="story-time"
          data-testid="story-time-value"
          className="w-10 text-right font-mono text-sm"
        >
          {value}
        </output>
      </div>
      <datalist id="story-time-stops">
        {stops.map((s) => (
          <option key={s} value={s} />
        ))}
      </datalist>
      {stops.length > 0 && (
        <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-ink-muted">
          <span>Changements :</span>
          {stops.map((s) => (
            <button
              key={s}
              type="button"
              onClick={() => onChange(s)}
              aria-pressed={s === value}
              className={`rounded px-2 py-0.5 font-mono ${s === value ? "bg-ink text-canvas" : "bg-raised hover:bg-overlay"}`}
            >
              ép. {s}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
