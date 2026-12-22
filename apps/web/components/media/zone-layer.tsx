"use client";

import { type PointerEvent, useRef, useState } from "react";
import { type Point, type ZoneShape, extend, pointAt, settled, svgPoints } from "@/lib/zone";

/** Draw a zone over a picture (L2-03): press, drag, release. What is outside it is dimmed. */
export function ZoneLayer({
  width,
  height,
  shape,
  points,
  onChange,
}: {
  width: number;
  height: number;
  shape: ZoneShape;
  points: readonly Point[];
  onChange: (points: Point[]) => void;
}) {
  const [drawing, setDrawing] = useState<Point[] | null>(null);
  const current = useRef<Point[] | null>(null);
  const at = (event: PointerEvent<SVGSVGElement>) =>
    pointAt(event.clientX, event.clientY, event.currentTarget.getBoundingClientRect());
  const update = (next: Point[] | null) => {
    current.current = next;
    setDrawing(next);
  };
  const shown = drawing ?? points;
  const outline = svgPoints(shown, width, height);
  return (
    <svg
      data-testid="zone-layer"
      data-drawn={String(points.length > 0)}
      role="img"
      aria-label="Zone à modifier"
      width={width}
      height={height}
      viewBox={`0 0 ${width} ${height}`}
      className="absolute inset-0 cursor-crosshair touch-none"
      onPointerDown={(event) => {
        event.preventDefault();
        event.currentTarget.setPointerCapture(event.pointerId);
        update([at(event)]);
      }}
      onPointerMove={(event) => {
        if (current.current) update(extend(shape, current.current, at(event)));
      }}
      onPointerUp={(event) => {
        if (!current.current) return;
        onChange(settled(extend(shape, current.current, at(event))));
        update(null);
      }}
      onPointerCancel={() => update(null)}
    >
      <rect width={width} height={height} fill="transparent" />
      {shown.length > 2 && (
        <>
          <path
            d={`M0 0H${width}V${height}H0Z M${outline.replaceAll(" ", "L")}Z`}
            fillRule="evenodd"
            className="fill-canvas/60"
          />
          <polygon
            points={outline}
            className="fill-transparent stroke-ink"
            strokeWidth={2}
            strokeDasharray="6 4"
          />
        </>
      )}
    </svg>
  );
}
