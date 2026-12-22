"use client";

import { type KeyboardEvent, type PointerEvent, useRef } from "react";
import { cn } from "@/lib/utils";

/**
 * A vertical handle between two panels (ST-21): drag it, or arrow keys once focused. `value`
 * is the width of the panel before it, in the unit of the caller; `perPixel` converts.
 */
export function Splitter({
  label,
  value,
  min,
  max,
  step,
  perPixel,
  onChange,
  testId,
  className,
}: {
  label: string;
  value: number;
  min: number;
  max: number;
  step: number;
  /** Units one pixel of drag is worth (measured when the drag starts). */
  perPixel: (handle: HTMLElement) => number;
  onChange: (value: number) => void;
  testId?: string;
  className?: string;
}) {
  const drag = useRef<{ x: number; value: number; per: number } | null>(null);
  const onPointerDown = (event: PointerEvent<HTMLDivElement>) => {
    drag.current = { x: event.clientX, value, per: perPixel(event.currentTarget) };
    event.currentTarget.setPointerCapture(event.pointerId);
  };
  const onPointerMove = (event: PointerEvent<HTMLDivElement>) => {
    const d = drag.current;
    if (d) onChange(d.value + (event.clientX - d.x) * d.per);
  };
  const onPointerUp = () => {
    drag.current = null;
  };
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === "ArrowRight") onChange(value + step);
    else if (event.key === "ArrowLeft") onChange(value - step);
    else return;
    event.preventDefault();
    event.stopPropagation(); // the arrows also move through the gallery
  };
  return (
    <div
      role="separator"
      tabIndex={0}
      aria-orientation="vertical"
      aria-label={label}
      aria-valuemin={min}
      aria-valuemax={max}
      aria-valuenow={value}
      data-testid={testId}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onKeyDown={onKeyDown}
      className={cn(
        "group relative w-3 shrink-0 cursor-col-resize touch-none outline-none",
        "after:absolute after:inset-y-2 after:left-1/2 after:w-0.5 after:-translate-x-1/2 after:rounded-full after:bg-transparent hover:after:bg-line-strong focus-visible:after:bg-ink",
        className,
      )}
    />
  );
}
