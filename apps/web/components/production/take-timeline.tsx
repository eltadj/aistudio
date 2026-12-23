"use client";

import { type KeyboardEvent, type PointerEvent, useState } from "react";
import { seconds, shotNumber } from "@/lib/episode";
import { type Defect, clipTime, defectTitle, defectWhere } from "@/lib/quality";
import {
  SERIES,
  type TakeReading,
  at,
  curvePath,
  defectMarks,
  level,
  likenessText,
  nearest,
} from "@/lib/reading";
import { cn } from "@/lib/utils";

const ROW = 14; // a row of defects, with its gap

/**
 * A take on its own time (S15): its shots, where its defects are, and how much each character
 * looks like their references, image after image. A click goes to that moment of the video.
 */
export function TakeTimeline({
  reading,
  defects,
  durationS,
  shot,
  nowS,
  onSeek,
  label,
}: {
  reading: Pick<TakeReading, "shots" | "likeness" | "drift_below">;
  defects: readonly Defect[];
  durationS: number;
  /** The shot of the page: its window stands out. */
  shot?: string;
  /** Where the video is. */
  nowS: number;
  onSeek: (seconds: number) => void;
  label: string;
}) {
  const marks = defectMarks(defects, durationS);
  const rows = Math.max(1, ...marks.map((m) => m.row + 1));
  return (
    <div className="flex flex-col gap-2 text-xs" role="group" aria-label={`Temps de ${label}`}>
      <Track label="Plans">
        <div className="relative h-5">
          {reading.shots.map((w) => (
            <button
              key={w.shot}
              type="button"
              data-testid="shot-window"
              data-shot={w.shot}
              onClick={() => onSeek(w.start_s)}
              title={`Plan ${shotNumber(w.shot)}, à ${clipTime(w.start_s)}`}
              aria-label={`Aller au plan ${shotNumber(w.shot)}, à ${clipTime(w.start_s)}`}
              className={cn(
                "absolute inset-y-0 overflow-hidden rounded-chip text-center tabular-nums hover:bg-overlay",
                w.shot === shot ? "bg-overlay font-medium text-ink" : "bg-raised text-ink-muted",
              )}
              style={{
                left: `${at(w.start_s, durationS)}%`,
                width: `calc(${at(w.end_s, durationS) - at(w.start_s, durationS)}% - 2px)`,
              }}
            >
              {shotNumber(w.shot)}
            </button>
          ))}
          <Playhead nowS={nowS} durationS={durationS} />
        </div>
      </Track>
      <Track label="Défauts">
        <div
          className="relative"
          style={{ height: rows * ROW }}
          data-testid="defect-track"
          data-count={marks.length}
        >
          <span aria-hidden="true" className="absolute inset-x-0 top-1.5 h-px bg-line" />
          {marks.map(({ defect, left, width, row }) => (
            <button
              key={defect.id}
              type="button"
              data-testid="defect-mark"
              data-code={defect.code}
              onClick={() => onSeek(defect.start_s)}
              title={`${defectTitle(defect)} · ${defectWhere(defect)}`}
              aria-label={`${defectTitle(defect)}, ${defectWhere(defect)} : voir ce moment`}
              className="group absolute flex h-3.5 items-center"
              style={{ left: `${left}%`, width: `${width}%`, top: row * ROW }}
            >
              <span
                className={cn(
                  "h-2 w-full rounded-full group-hover:h-3",
                  defect.status === "fixed" || defect.status === "accepted"
                    ? "bg-line-strong"
                    : defect.sure
                      ? "bg-danger"
                      : "bg-cost",
                )}
              />
            </button>
          ))}
          <Playhead nowS={nowS} durationS={durationS} />
        </div>
      </Track>
      {reading.likeness.length > 0 && (
        <LikenessChart
          likeness={reading.likeness}
          driftBelow={reading.drift_below}
          durationS={durationS}
          nowS={nowS}
          onSeek={onSeek}
        />
      )}
      <Track label="">
        <div className="relative h-4 text-ink-muted tabular-nums">
          <span className="absolute left-0">0:00</span>
          <span className="absolute right-0">{clipTime(durationS)}</span>
        </div>
      </Track>
    </div>
  );
}

/** A row of the drawing: every one starts at the same place, under the same moment. */
function Track({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[5.25rem_minmax(0,1fr)] items-start gap-3">
      <span className="truncate text-ink-muted">{label}</span>
      {children}
    </div>
  );
}

function Playhead({ nowS, durationS }: { nowS: number; durationS: number }) {
  return (
    <span
      aria-hidden="true"
      className="pointer-events-none absolute inset-y-0 w-px bg-ink"
      style={{ left: `${at(nowS, durationS)}%` }}
    />
  );
}

/**
 * How much each character looks like their references over the clip, from 0 to 1. Under the
 * dashed line, it is somebody else. The nearest measure follows the pointer or the arrow keys.
 */
export function LikenessChart({
  likeness,
  driftBelow,
  durationS,
  nowS,
  onSeek,
}: {
  likeness: TakeReading["likeness"];
  driftBelow: number;
  durationS: number;
  nowS: number;
  onSeek: (seconds: number) => void;
}) {
  const [over, setOver] = useState<number | null>(null);
  const drawn = likeness.slice(0, SERIES.length);
  const moments = [...new Set(drawn.flatMap((l) => l.curve.map((p) => p.at_s)))].sort(
    (a, b) => a - b,
  );
  const shown = over ?? nowS;
  const readOut = drawn.map((l) => ({ name: l.entity.name, point: nearest(l.curve, shown) }));
  const said = readOut
    .map((r) => `${r.name} ${r.point ? likenessText(r.point.value) : "non mesuré"}`)
    .join(", ");
  const follow = (event: PointerEvent<HTMLDivElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    const wanted = ((event.clientX - box.left) / box.width) * durationS;
    // On a measure, never between two.
    setOver(
      moments.reduce(
        (best, m) => (Math.abs(m - wanted) < Math.abs(best - wanted) ? m : best),
        moments[0] ?? 0,
      ),
    );
  };
  const step = (event: KeyboardEvent<HTMLDivElement>) => {
    const by = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    if (!by || moments.length === 0) return;
    event.preventDefault();
    const next =
      by > 0
        ? moments.find((m) => m > shown + 0.001)
        : [...moments].reverse().find((m) => m < shown - 0.001);
    if (next === undefined) return;
    setOver(null);
    onSeek(next);
  };
  return (
    <figure className="flex flex-col gap-1" data-testid="likeness" data-series={likeness.length}>
      <Track label="Ressemblance">
        <div className="flex flex-col gap-1.5">
          <ul className="flex flex-wrap gap-x-3 gap-y-0.5">
            {drawn.map((l, i) => {
              const point = readOut[i]!.point;
              return (
                <li key={l.entity.id} className="flex items-center gap-1.5">
                  <span
                    aria-hidden="true"
                    className={cn("h-0.5 w-3 rounded-full", SERIES[i]!.key)}
                  />
                  {l.entity.name}
                  <span className="font-medium tabular-nums">
                    {point ? likenessText(point.value) : "—"}
                  </span>
                </li>
              );
            })}
          </ul>
          <div
            role="slider"
            tabIndex={0}
            aria-label="Ressemblance au fil du clip"
            aria-valuemin={0}
            aria-valuemax={durationS}
            aria-valuenow={shown}
            aria-valuetext={`À ${clipTime(shown)} : ${said}`}
            onPointerMove={follow}
            onPointerLeave={() => setOver(null)}
            onClick={() => over !== null && onSeek(over)}
            onKeyDown={step}
            className="relative h-20 cursor-crosshair"
          >
            {[1, 0].map((v) => (
              <span
                key={v}
                aria-hidden="true"
                className="absolute right-full mr-1 -translate-y-1/2 text-ink-muted tabular-nums"
                style={{ top: `${level(v)}%` }}
              >
                {v}
              </span>
            ))}
            <svg
              aria-hidden="true"
              viewBox="0 0 100 100"
              preserveAspectRatio="none"
              className="absolute inset-0 size-full overflow-visible"
            >
              {[0, 50, 100].map((y) => (
                <line
                  key={y}
                  x1={0}
                  x2={100}
                  y1={y}
                  y2={y}
                  vectorEffect="non-scaling-stroke"
                  className="stroke-line"
                />
              ))}
              <line
                x1={0}
                x2={100}
                y1={level(driftBelow)}
                y2={level(driftBelow)}
                vectorEffect="non-scaling-stroke"
                strokeWidth={1.5}
                strokeDasharray="6 4"
                className="stroke-ink-muted"
              />
              {drawn.map((l, i) => (
                <path
                  key={l.entity.id}
                  d={curvePath(l.curve, durationS)}
                  fill="none"
                  stroke="currentColor"
                  strokeWidth={2}
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  vectorEffect="non-scaling-stroke"
                  className={SERIES[i]!.line}
                />
              ))}
            </svg>
            {over !== null && (
              <span
                aria-hidden="true"
                className="pointer-events-none absolute inset-y-0 w-px bg-ink-muted"
                style={{ left: `${at(over, durationS)}%` }}
              />
            )}
            {readOut.map(
              ({ name, point }, i) =>
                point && (
                  <span
                    key={name}
                    aria-hidden="true"
                    className={cn(
                      "pointer-events-none absolute size-2.5 -translate-1/2 rounded-full ring-2 ring-panel",
                      SERIES[i]!.key,
                    )}
                    style={{
                      left: `${at(point.at_s, durationS)}%`,
                      top: `${level(point.value)}%`,
                    }}
                  />
                ),
            )}
            <Playhead nowS={nowS} durationS={durationS} />
          </div>
          <figcaption className="text-ink-muted">
            Sous {likenessText(driftBelow)} (pointillés), ce n’est plus la même personne.
          </figcaption>
          <details>
            <summary className="cursor-pointer text-ink-muted hover:text-ink">
              Voir les mesures
            </summary>
            <div
              className="mt-1 max-h-48 overflow-auto"
              tabIndex={0}
              role="region"
              aria-label="Mesures"
            >
              <table className="w-full tabular-nums">
                <thead>
                  <tr className="text-left text-ink-muted">
                    <th className="py-0.5 pr-3 font-normal">Moment</th>
                    {likeness.map((l) => (
                      <th key={l.entity.id} className="py-0.5 pr-3 font-normal">
                        {l.entity.name}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {moments.map((m) => (
                    <tr key={m} className="border-t border-line">
                      <td className="py-0.5 pr-3">{seconds(m)}</td>
                      {likeness.map((l) => {
                        const point = l.curve.find((p) => p.at_s === m);
                        return (
                          <td key={l.entity.id} className="py-0.5 pr-3">
                            {point ? likenessText(point.value) : "—"}
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        </div>
      </Track>
    </figure>
  );
}
