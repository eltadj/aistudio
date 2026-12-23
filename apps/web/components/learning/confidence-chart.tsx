"use client";

import { type KeyboardEvent, type PointerEvent, useMemo, useState } from "react";
import {
  type Calibration,
  SERIES,
  chartPoints,
  clips,
  nearestPoint,
  percent,
  pointText,
} from "@/lib/learning";
import { cn } from "@/lib/utils";

const TICKS = [0, 0.5, 1];

/**
 * What the studio said of its clips, against what a person kept (ADR 0019). On the dashed line,
 * it says exactly what happens; under it, it is too sure of itself. A point is read by pointing
 * near it or with the arrows; the same figures are in the table.
 */
export function ConfidenceChart({ calibration }: { calibration: Calibration }) {
  const all = useMemo(() => chartPoints(calibration), [calibration]);
  const [over, setOver] = useState<number | null>(null);
  const shown = over === null ? null : (all[over] ?? null);
  const series = calibration.active ? (["before", "after"] as const) : (["before"] as const);

  const follow = (event: PointerEvent<HTMLDivElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    setOver(
      nearestPoint(
        all,
        (event.clientX - box.left) / box.width,
        1 - (event.clientY - box.top) / box.height,
      ),
    );
  };
  const step = (event: KeyboardEvent<HTMLDivElement>) => {
    const next = {
      ArrowLeft: (over ?? all.length) - 1,
      ArrowRight: (over ?? -1) + 1,
      Home: 0,
      End: all.length - 1,
    }[event.key];
    if (next === undefined || all.length === 0) return;
    event.preventDefault();
    setOver(Math.min(all.length - 1, Math.max(0, next)));
  };

  return (
    <figure className="space-y-3" data-testid="confidence-chart" data-points={all.length}>
      <ul className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
        {series.map((s) => (
          <li key={s} className="flex items-center gap-1.5" data-series={s}>
            <span aria-hidden="true" className={cn("size-2.5 rounded-full", SERIES[s].dot)} />
            {SERIES[s].label}
          </li>
        ))}
        <li className="flex items-center gap-1.5 text-ink-muted">
          <span aria-hidden="true" className="w-4 border-t border-dashed border-ink-muted" />
          Confiance juste
        </li>
      </ul>
      <div className="grid max-w-xl grid-cols-[2.75rem_minmax(0,1fr)] gap-x-2 gap-y-1.5">
        <div aria-hidden="true" className="relative text-right text-xs text-ink-muted tabular-nums">
          {TICKS.map((t) => (
            <span
              key={t}
              className="absolute right-0 -translate-y-1/2"
              style={{ top: `${(1 - t) * 100}%` }}
            >
              {percent(t)}
            </span>
          ))}
        </div>
        <div
          role="slider"
          tabIndex={0}
          aria-label="Confiance du studio et clips gardés"
          aria-valuemin={0}
          aria-valuemax={Math.max(0, all.length - 1)}
          aria-valuenow={over ?? 0}
          aria-valuetext={shown ? pointText(shown) : `${all.length} points`}
          onPointerMove={follow}
          onPointerLeave={() => setOver(null)}
          onBlur={() => setOver(null)}
          onKeyDown={step}
          className="relative aspect-[3/2] cursor-crosshair"
        >
          <svg
            aria-hidden="true"
            viewBox="0 0 100 100"
            preserveAspectRatio="none"
            className="absolute inset-0 size-full overflow-visible"
          >
            {TICKS.map((t) => (
              <g key={t} className="stroke-line">
                <line x1={0} x2={100} y1={t * 100} y2={t * 100} vectorEffect="non-scaling-stroke" />
                <line x1={t * 100} x2={t * 100} y1={0} y2={100} vectorEffect="non-scaling-stroke" />
              </g>
            ))}
            <line
              x1={0}
              y1={100}
              x2={100}
              y2={0}
              vectorEffect="non-scaling-stroke"
              strokeWidth={1.5}
              strokeDasharray="6 4"
              className="stroke-ink-muted"
            />
            {series.map((s) => (
              <polyline
                key={s}
                points={all
                  .filter((p) => p.series === s)
                  .map((p) => `${p.said * 100},${(1 - p.kept) * 100}`)
                  .join(" ")}
                fill="none"
                stroke="currentColor"
                strokeWidth={2}
                strokeLinecap="round"
                strokeLinejoin="round"
                vectorEffect="non-scaling-stroke"
                className={SERIES[s].line}
              />
            ))}
          </svg>
          {all.map((p, i) => (
            <span
              key={`${p.series}-${p.said}`}
              aria-hidden="true"
              data-point={p.series}
              className={cn(
                "absolute size-2.5 -translate-x-1/2 translate-y-1/2 rounded-full ring-2 ring-panel",
                SERIES[p.series].dot,
                i === over && "size-3.5 ring-ink",
              )}
              style={{ left: `${p.said * 100}%`, bottom: `${p.kept * 100}%` }}
            />
          ))}
        </div>
        <span aria-hidden="true" />
        <div
          aria-hidden="true"
          className="flex justify-between text-xs text-ink-muted tabular-nums"
        >
          {TICKS.map((t) => (
            <span key={t}>{percent(t)}</span>
          ))}
        </div>
      </div>
      <figcaption className="min-h-10 max-w-xl text-sm text-ink-muted" data-testid="point-read">
        {shown
          ? `${pointText(shown)}.`
          : "De gauche à droite, à quel point le studio se disait sûr ; de bas en haut, la part des clips que vous avez gardés."}
      </figcaption>
    </figure>
  );
}

/** The figures of the chart. */
export function ConfidenceTable({ calibration }: { calibration: Calibration }) {
  return (
    <details className="max-w-xl text-sm">
      <summary className="cursor-pointer text-ink-muted hover:text-ink">Voir les chiffres</summary>
      <table className="mt-3 w-full" data-testid="confidence-table">
        <thead className="text-xs text-ink-muted">
          <tr>
            <th scope="col" className="py-1.5 text-left font-normal">
              Mesure
            </th>
            <th scope="col" className="py-1.5 text-right font-normal">
              Confiance dite
            </th>
            <th scope="col" className="py-1.5 text-right font-normal">
              Clips gardés
            </th>
            <th scope="col" className="py-1.5 text-right font-normal">
              Sur
            </th>
          </tr>
        </thead>
        <tbody>
          {chartPoints(calibration).map((p) => (
            <tr key={`${p.series}-${p.said}`} className="border-t border-line">
              <th scope="row" className="py-1.5 text-left font-normal">
                {SERIES[p.series].label}
              </th>
              <td className="py-1.5 text-right tabular-nums">{percent(p.said)}</td>
              <td className="py-1.5 text-right tabular-nums">{percent(p.kept)}</td>
              <td className="py-1.5 text-right text-ink-muted tabular-nums">{clips(p.clips)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </details>
  );
}
