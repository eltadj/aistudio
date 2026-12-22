"use client";

import { useState } from "react";
import { ZoneLayer } from "@/components/media/zone-layer";
import { Thumb } from "@/components/studio/thumb";
import type { Point, ZoneShape } from "@/lib/zone";

const W = 180;
const H = 240;
const STATES: { shape: ZoneShape; label: string; points: Point[] }[] = [
  { shape: "rect", label: "Rien de dessiné", points: [] },
  {
    shape: "rect",
    label: "Rectangle",
    points: [
      [0.25, 0.1],
      [0.75, 0.1],
      [0.75, 0.35],
      [0.25, 0.35],
    ],
  },
  {
    shape: "lasso",
    label: "Lasso",
    points: [
      [0.3, 0.45],
      [0.5, 0.38],
      [0.75, 0.5],
      [0.7, 0.8],
      [0.45, 0.9],
      [0.22, 0.7],
    ],
  },
];

/** The zone of an edit over a picture (L2-03): each can be drawn again. */
export function ZoneDemo() {
  const [drawn, setDrawn] = useState(STATES.map((s) => s.points));
  return (
    <div className="flex flex-wrap gap-6">
      {STATES.map((state, i) => (
        <figure key={state.label} className="flex flex-col gap-2 text-xs text-ink-muted">
          <div className="relative" style={{ width: W, height: H }}>
            <Thumb alt="" seed="zone" label="Mi" ratio={`${W} / ${H}`} className="h-full w-full" />
            <ZoneLayer
              width={W}
              height={H}
              shape={state.shape}
              points={drawn[i]!}
              onChange={(points) => setDrawn((all) => all.map((p, j) => (j === i ? points : p)))}
            />
          </div>
          <figcaption>{state.label}</figcaption>
        </figure>
      ))}
    </div>
  );
}
