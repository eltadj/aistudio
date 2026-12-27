"use client";

import { type KeyboardEvent, type PointerEvent, useMemo, useState } from "react";
import { type CostReport, SPACES, barText, dayBars, dayLabel, topOf } from "@/lib/costs";
import { formatUsd, formatUsdShort } from "@/lib/format";
import { cn } from "@/lib/utils";

/** The colour of a space, whatever the others spent. */
const FILL = ["bg-series-1", "bg-series-2", "bg-series-3", "bg-series-4"] as const;

/**
 * What each day cost, the Lab and the production one over the other (S17, M7-05). A day is read
 * by pointing at it or with the arrows; the same figures are the « Jour » table under it.
 */
export function DayChart({
  report,
  now,
}: {
  report: Pick<CostReport, "since" | "timezone" | "by_day" | "totals">;
  now: number;
}) {
  const bars = useMemo(() => dayBars(report, now), [report, now]);
  const [over, setOver] = useState<number | null>(null);
  const top = topOf(bars);
  const shown = over === null ? null : bars[Math.min(over, bars.length - 1)]!;
  // A space that spent nothing over the whole period is not a series.
  const used = SPACES.map((s, i) => ({
    ...s,
    fill: FILL[i]!,
    usd: bars.reduce((sum, b) => sum + b.spaces[i]!.usd, 0),
    drawn: bars.some((b) => b.spaces[i]!.usd !== 0),
  })).filter((s) => s.drawn);

  const follow = (event: PointerEvent<HTMLDivElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    const at = Math.floor(((event.clientX - box.left) / box.width) * bars.length);
    setOver(Math.min(bars.length - 1, Math.max(0, at)));
  };
  const step = (event: KeyboardEvent<HTMLDivElement>) => {
    const at = over ?? bars.length;
    const next = {
      ArrowLeft: at - 1,
      ArrowRight: at + 1,
      Home: 0,
      End: bars.length - 1,
    }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    setOver(Math.min(bars.length - 1, Math.max(0, next)));
  };

  return (
    <figure className="space-y-3" data-testid="day-chart" data-days={bars.length}>
      <figcaption className="flex flex-wrap items-baseline gap-x-4 gap-y-1 text-sm">
        <span className="min-w-36 font-medium" data-testid="day-shown">
          {shown ? dayLabel(shown.day) : "Toute la période"}
        </span>
        <ul className="flex flex-wrap gap-x-4 gap-y-1">
          {used.map((s) => (
            <li key={s.id} className="flex items-center gap-1.5 text-ink-muted" data-space={s.id}>
              <span aria-hidden="true" className={cn("size-2.5 rounded-[2px]", s.fill)} />
              {s.label}
              <span className="text-ink tabular-nums">
                {formatUsd(shown ? shown.spaces.find((x) => x.id === s.id)!.usd : s.usd)}
              </span>
            </li>
          ))}
        </ul>
      </figcaption>
      <div className="flex gap-2">
        <div
          aria-hidden="true"
          className="flex h-36 w-10 flex-col justify-between text-right text-xs leading-none text-ink-muted tabular-nums"
        >
          <span>{formatUsdShort(top)}</span>
          <span>0</span>
        </div>
        <div className="min-w-0 flex-1">
          <div
            role="slider"
            tabIndex={0}
            aria-label="Dépenses jour par jour"
            aria-valuemin={0}
            aria-valuemax={bars.length - 1}
            aria-valuenow={over ?? bars.length - 1}
            aria-valuetext={barText(shown ?? bars[bars.length - 1]!, formatUsd)}
            onPointerMove={follow}
            onPointerLeave={() => setOver(null)}
            onBlur={() => setOver(null)}
            onKeyDown={step}
            className="flex h-36 items-stretch border-y border-t-line/60 border-b-line-strong"
          >
            {bars.map((bar, i) => (
              <div
                key={bar.day}
                data-day={bar.day}
                className={cn(
                  "flex min-w-0 flex-1 flex-col-reverse items-center gap-0.5 px-px",
                  i === over && "bg-raised",
                )}
              >
                {bar.spaces.map(
                  (s, k) =>
                    s.usd > 0 && (
                      <span
                        key={s.id}
                        data-space={s.id}
                        className={cn("min-h-0.5 w-full max-w-6 last:rounded-t-[4px]", FILL[k])}
                        style={{ height: `${(s.usd / top) * 100}%` }}
                      />
                    ),
                )}
              </div>
            ))}
          </div>
          <div
            aria-hidden="true"
            className="mt-1.5 flex justify-between text-xs text-ink-muted tabular-nums"
          >
            <span>{dayLabel(bars[0]!.day)}</span>
            <span>Aujourd’hui</span>
          </div>
        </div>
      </div>
    </figure>
  );
}
